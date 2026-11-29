"""Measure short-cooldown interruption and recovery of an already delivered job."""

import argparse
import json
import math
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import requests

from kube_local import Cluster, DEFAULT_KUBECONFIG, GATEWAY
from load_test import (
    FIELDS, TERMINAL, Row, local_session, new_run, read_job, submit_jobs, summarize, write_json, write_rows,
)
from smoke import TIMELINE_FIELDS, read_sample

COOLDOWN = 2
GRACE = 4
TTFT = "18s"
WORKER_ENV = {"DRAIN_TIMEOUT": "1", "VISIBILITY_TIMEOUT_MS": "24000"}
TIMELINE = (*TIMELINE_FIELDS, "phase", "job_id", "status", "attempts", "pending")

OWN_PENDING_LUA = """
local pending = redis.call('XPENDING', KEYS[1], ARGV[1], '-', '+', 2)
for _, item in ipairs(pending) do
    local entry = redis.call('XRANGE', KEYS[1], item[1], item[1])
    local fields = entry[1] and entry[1][2] or {}
    for i = 1, #fields, 2 do
        if fields[i] == 'job_id' and fields[i + 1] == ARGV[2] then return 1 end
    end
end
return 0
"""


def initial_zero(sample: Row) -> bool:
    return sample["desired"] == sample["ready"] == sample["pods"] == 0


def baseline_stranded(sample: Row) -> bool:
    return initial_zero(sample) and sample["status"] == "running" and sample["pending"] == 1


def was_interrupted(samples: Sequence[Row]) -> bool:
    return any(sample["desired"] == 0 and sample["status"] == "running" for sample in samples)


def long_job_verdict(
    job_id: str, recovered: Row, mitigated: Row, samples: Sequence[Row], stranded: bool,
) -> bool:
    return (
        stranded
        and recovered["job_id"] == job_id
        and recovered["status"] == mitigated["status"] == "done"
        and int(recovered["attempts"] or 0) > 1
        and int(mitigated["attempts"] or 0) == 1
        and any(sample["status"] == "running" and sample["desired"] != 0 for sample in samples)
        and not was_interrupted(samples)
    )


def wait_idle(
    cluster: Cluster, timeout: float, clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> None:
    deadline = clock() + timeout
    while clock() < deadline:
        if initial_zero(read_sample(cluster)):
            return
        sleep(0.5)
    raise TimeoutError("Worker deployment did not return to idle")


def worker_edits(pod: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    root = "/spec/template/spec"
    backend_index, backend = next(
        (i, c) for i, c in enumerate(pod["initContainers"]) if c["name"] == "backend"
    )
    worker_index, worker = next(
        (i, c) for i, c in enumerate(pod["containers"]) if c["name"] == "worker"
    )
    args = list(backend["args"])
    args[args.index("--time-to-first-token") + 1] = TTFT
    fields = [
        (f"{root}/terminationGracePeriodSeconds", pod["terminationGracePeriodSeconds"], GRACE),
        (f"{root}/initContainers/{backend_index}/args", backend["args"], args),
        (f"{root}/containers/{worker_index}/env", worker["env"], [
            {**var, "value": WORKER_ENV[var["name"]]} if var["name"] in WORKER_ENV else var
            for var in worker["env"]
        ]),
    ]
    change = [{"op": "replace", "path": path, "value": new} for path, _, new in fields]
    restore = [{"op": "replace", "path": path, "value": old} for path, old, _ in fields]
    return change, restore


def patch_worker(cluster: Cluster, edits: list[dict[str, Any]]) -> None:
    cluster.run("patch", "deployment/worker", "--type=json", "-p", json.dumps(edits))


def patch_scaler(cluster: Cluster, cooldown: int, triggers: list[dict[str, Any]]) -> None:
    patch = {"spec": {"cooldownPeriod": cooldown, "triggers": triggers}}
    cluster.run("patch", "scaledobject/worker", "--type=merge", "-p", json.dumps(patch))


def observe_job(
    cluster: Cluster, session: requests.Session, gateway: str, job_id: str, phase: str,
    timeout: float, timeline: list[Row], clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> tuple[Row, bool]:
    deadline = clock() + timeout
    latest: Row = {"job_id": job_id, "status": "unresolved", "attempts": None}
    while clock() < deadline:
        sample = read_sample(cluster)
        latest = read_job(session, gateway, job_id)
        pending = None
        if phase == "lag_only" and initial_zero(sample) and latest["status"] == "running":
            pending = int(cluster.redis("EVAL", OWN_PENDING_LUA, "1", "jobs", "workers", job_id))
        row = {**sample, "phase": phase, "job_id": job_id, "status": latest["status"],
               "attempts": latest.get("attempts"), "pending": pending}
        timeline.append(row)
        if baseline_stranded(row):
            return latest, True
        if latest["status"] in TERMINAL:
            return latest, False
        sleep(0.5)
    return latest, False


def run_long_jobs(
    cluster: Cluster, session: requests.Session, gateway: str, run: Path, seed: int,
    timeout: float, clock: Callable[[], int] = time.time_ns,
) -> dict[str, object]:
    settings = cluster.settings()
    scaler = settings["keda"]
    triggers = scaler["triggers"]
    lag_only = [trigger for trigger in triggers if "lagCount" in trigger["metadata"]]
    if len(lag_only) != 1 or not any("pendingEntriesCount" in t["metadata"] for t in triggers):
        raise RuntimeError("Expected both the lag and pending-entries triggers")
    change, restore = worker_edits(cluster.deployment()["spec"]["template"]["spec"])
    write_json(run / "settings.json", {
        **settings, "seed": seed, "max_tokens": 1, "short_cooldown": COOLDOWN, "grace": GRACE,
        "scaledown_triggers": lag_only, "long_ttft": TTFT, "worker_env_overrides": WORKER_ENV,
    })

    timeline: list[Row] = []
    jobs: dict[str, Row] = {}
    accepted: list[Row] = []
    wait_idle(cluster, timeout)
    try:
        patch_worker(cluster, change)
        patch_scaler(cluster, COOLDOWN, lag_only)
        job_id = submit_jobs(session, gateway, 1, seed, f"{run.name}-lag-only", 1)[0]
        accepted.append({"phase": "lag_only", "job_id": job_id})
        jobs["lag_only"], stranded = observe_job(
            cluster, session, gateway, job_id, "lag_only", timeout, timeline,
        )
        restore_at = clock() // 1_000_000
        patch_scaler(cluster, COOLDOWN, triggers)
        jobs["recovery"], _ = observe_job(cluster, session, gateway, job_id, "recovery", timeout, timeline)
        totals = summarize([jobs["recovery"]])
        duplicates = int(cluster.redis("HGET", f"job:{job_id}", "duplicate_completions") or 0)
        result: dict[str, object] = {
            **totals, "passed": False, "stranded": stranded, "recovery_trigger_restored_at_ms": restore_at,
            "baseline_job_id": job_id, "baseline_recovery_attempts": jobs["recovery"].get("attempts"),
            "duplicates": duplicates,
        }
        if jobs["recovery"]["status"] == "done":
            wait_idle(cluster, timeout)
            second_id = submit_jobs(session, gateway, 1, seed, f"{run.name}-mitigated", 1)[0]
            accepted.append({"phase": "mitigated", "job_id": second_id})
            evidence_start = len(timeline)
            jobs["mitigated"], _ = observe_job(
                cluster, session, gateway, second_id, "mitigated", timeout, timeline,
            )
            result.update(summarize([jobs["recovery"], jobs["mitigated"]]))
            result["duplicates"] = duplicates + int(
                cluster.redis("HGET", f"job:{second_id}", "duplicate_completions") or 0
            )
            result["mitigation_interrupted"] = was_interrupted(timeline[evidence_start:])
            result["passed"] = long_job_verdict(
                job_id, jobs["recovery"], jobs["mitigated"], timeline[evidence_start:], stranded,
            )
            wait_idle(cluster, timeout)
    finally:
        try:
            patch_scaler(cluster, scaler["cooldownPeriod"], triggers)
        finally:
            try:
                patch_worker(cluster, restore)
            finally:
                write_rows(run / "timeline.csv", timeline, TIMELINE)
                write_rows(run / "accepted.csv", accepted, ("phase", "job_id"))
                write_rows(run / "jobs.csv", [{"phase": phase, **row} for phase, row in jobs.items()],
                           ("phase", *FIELDS))
                write_json(run / "events.json", cluster.events())
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kubeconfig", type=Path, default=DEFAULT_KUBECONFIG)
    parser.add_argument("--gateway", default=GATEWAY)
    parser.add_argument("--results", type=Path, default=Path("results/local/e3/longjob"))
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--timeout", type=float, default=90)
    args = parser.parse_args()
    if not math.isfinite(args.timeout) or args.timeout <= 0:
        parser.error("timeout must be finite and positive")
    run = new_run(args.results)
    print(run, flush=True)
    with local_session() as session:
        outcome = run_long_jobs(Cluster(args.kubeconfig), session, args.gateway, run,
                                args.seed, args.timeout)
    write_json(run / "outcome.json", outcome)
    print(json.dumps(outcome))
    return int(not outcome["passed"])


if __name__ == "__main__":
    raise SystemExit(main())
