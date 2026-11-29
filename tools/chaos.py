"""Exercise a fault in the local kind cluster and record each accepted job."""

import argparse
import json
import math
import random
import subprocess
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import requests

from kube_local import Cluster, DEFAULT_KUBECONFIG, GATEWAY
from load_test import Row, TERMINAL, local_session, new_run, run_burst, summarize, write_json, write_rows
from smoke import TIMELINE_FIELDS, is_idle, read_sample

PAUSE = "autoscaling.keda.sh/paused-replicas"
DUPLICATES = """
local total = 0
for _, key in ipairs(KEYS) do
  total = total + (tonumber(redis.call('HGET', key, 'duplicate_completions')) or 0)
end
return total
"""


def wait_for(
    condition: Callable[[], bool], description: str, timeout: float = 90,
    clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep,
) -> None:
    deadline = clock() + timeout
    while clock() < deadline:
        if condition():
            return
        sleep(max(0, min(0.5, deadline - clock())))
    raise TimeoutError(description)


def ready(pod: dict[str, Any]) -> bool:
    return ("deletionTimestamp" not in pod["metadata"] and
            any(c["type"] == "Ready" and c["status"] == "True"
                for c in pod["status"].get("conditions", [])))


def ready_pods(pods: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted((pod for pod in pods if ready(pod)), key=lambda pod: pod["metadata"]["name"])


def patch(cluster: Cluster, resource: str, content: dict[str, Any], mode: str = "merge") -> None:
    cluster.run("patch", resource, "--type", mode, "-p", json.dumps(content))


def duplicate_count(cluster: Cluster, rows: list[Row]) -> int:
    keys = [f"job:{row['job_id']}" for row in rows]
    return int(cluster.redis("EVAL", DUPLICATES, str(len(keys)), *keys))


class Experiment:
    def __init__(
        self, cluster: Cluster, scenario: str, seed: int,
        clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.cluster = cluster
        self.scenario = scenario
        self.rng = random.Random(seed)
        self.clock = clock
        self.sleep = sleep
        self.timeline: list[dict[str, int]] = []
        self.actions: list[dict[str, Any]] = []
        self.next_kill: float | None = None
        self.error: str | None = None
        self.max_replicas = 0

    def sample(self) -> dict[str, int]:
        snapshot = read_sample(self.cluster)
        self.timeline.append(snapshot)
        return snapshot

    def record(self, action: str, **details: Any) -> None:
        self.actions.append({"action": action, "at_ms": time.time_ns() // 1_000_000, **details})

    def observe(self, rows: list[Row]) -> None:
        snapshot = self.sample()
        open_jobs = sum(row["status"] not in TERMINAL for row in rows)
        if not open_jobs or not snapshot["ready"]:
            return
        pods = ready_pods(self.cluster.workers())
        if not pods:
            return
        if self.scenario == "kill":
            self.kill(pods, open_jobs)
        elif not self.actions:
            if self.scenario == "scaledown":
                self.scale_down(open_jobs)
            elif self.scenario == "redis" and len(pods) >= self.max_replicas:
                self.restart_redis(open_jobs, pods)

    def kill(self, pods: list[dict[str, Any]], open_jobs: int) -> None:
        if self.next_kill is None:
            self.next_kill = self.clock() + 20
        if self.clock() < self.next_kill:
            return
        victim = self.rng.choice(pods)["metadata"]
        self.cluster.run("delete", "pod", victim["name"], "--grace-period=0", "--force", "--wait=false")
        self.record("worker_deleted", pod=victim["name"], uid=victim["uid"], open_jobs=open_jobs)
        self.next_kill = self.clock() + 20

    def scale_down(self, open_jobs: int) -> None:
        self.cluster.run("annotate", "scaledobject/worker", f"{PAUSE}=0", "--overwrite")
        self.record("zero_requested", open_jobs=open_jobs)
        try:
            wait_for(lambda: is_idle(self.sample()), "Forced scale-down did not remove worker pods",
                     clock=self.clock, sleep=self.sleep)
            self.record("zero_reached")
            self.sleep(30)
        finally:
            self.cluster.run("annotate", "scaledobject/worker", f"{PAUSE}-")
            self.record("scaling_restored")

    def restart_redis(self, open_jobs: int, workers: list[dict[str, Any]]) -> None:
        pod = self.cluster.data("get", "pod", "redis-0")
        original_uid = pod["metadata"]["uid"]
        before = {worker["metadata"]["uid"]: worker["metadata"]["name"] for worker in workers}
        self.cluster.run("delete", "pod", "redis-0", "--wait=false")
        self.record("redis_deleted", uid=original_uid, open_jobs=open_jobs)
        wait_for(lambda: self.redis_replaced(original_uid), "Redis replacement pod did not become ready",
                 clock=self.clock, sleep=self.sleep)
        after = {worker["metadata"]["uid"] for worker in ready_pods(self.cluster.workers())}
        self.record("redis_ready", surviving_workers=sorted(before[uid] for uid in before.keys() & after))

    def redis_replaced(self, original_uid: str) -> bool:
        for pod in self.cluster.data("get", "pods", "-l", "app=redis")["items"]:
            if ready(pod) and pod["metadata"]["uid"] != original_uid:
                self.actions[-1]["replacement_uid"] = pod["metadata"]["uid"]
                return True
        return False


def slow_backend(cluster: Cluster) -> list[str]:
    spec = cluster.deployment()["spec"]["template"]["spec"]
    args = next(c["args"] for c in spec["initContainers"] if c["name"] == "backend")
    updated = list(args)
    updated[updated.index("--time-to-first-token") + 1] = "1200ms"
    set_backend_args(cluster, updated)
    return args


def set_backend_args(cluster: Cluster, args: list[str]) -> None:
    patch(cluster, "deployment/worker", {"spec": {"template": {"spec": {
        "initContainers": [{"name": "backend", "args": args}],
    }}}}, "strategic")


def redis_recovery_count(cluster: Cluster, rows: list[Row], action: dict[str, Any]) -> int:
    keys = [f"job:{row['job_id']}" for row in rows]
    program = """
local since = tonumber(ARGV[1])
local workers = {}
for i = 2, #ARGV do workers[ARGV[i]] = true end
local total = 0
for _, key in ipairs(KEYS) do
  local job = redis.call('HMGET', key, 'worker', 'finished_at', 'status')
  if job[3] == 'done' and workers[job[1]] and tonumber(job[2]) >= since then
    total = total + 1
  end
end
return total
"""
    return int(cluster.redis("EVAL", program, str(len(keys)), *keys, str(action["at_ms"]),
                             *action["surviving_workers"]))


def run_experiment(
    args: argparse.Namespace, cluster: Cluster, session: requests.Session, run: Path,
) -> dict[str, Any]:
    experiment = Experiment(cluster, args.scenario, args.seed)
    wait_for(lambda: is_idle(experiment.sample()), "Worker deployment did not become idle")
    scaler = cluster.data("get", "scaledobject", "worker")
    annotations = scaler["metadata"].get("annotations", {})
    if any(key.startswith("autoscaling.keda.sh/paused") for key in annotations):
        raise RuntimeError("Clear the ScaledObject pause before starting a chaos run")
    experiment.max_replicas = scaler["spec"]["maxReplicaCount"]
    original_args = slow_backend(cluster) if args.scenario in {"kill", "redis"} else None

    def observe(rows: list[Row]) -> None:
        if experiment.error is None:
            try:
                experiment.observe(rows)
            except (TimeoutError, subprocess.SubprocessError) as error:
                experiment.error = str(error)
                experiment.record("fault_error", error=experiment.error)

    try:
        settings = cluster.settings()
        write_json(run / "settings.json", {**settings, "seed": args.seed, "burst": args.burst,
                   "max_tokens": args.max_tokens, "scenario": args.scenario})
        rows = run_burst(session, GATEWAY, run, args.burst, args.seed, args.max_tokens,
                         args.timeout, observe=observe)
        if all(row["status"] in TERMINAL for row in rows):
            wait_for(lambda: is_idle(experiment.sample()), "Workers did not finish draining")
        duplicates = duplicate_count(cluster, rows)
        outcome = {**summarize(rows), "duplicates": duplicates,
                   "retried_jobs": sum(int(row.get("attempts") or 0) > 1 for row in rows)}
        passed = outcome["done"] == args.burst and bool(experiment.actions) and not experiment.error
        if args.scenario == "redis":
            recovery = next((a for a in experiment.actions if a["action"] == "redis_ready"), None)
            count = redis_recovery_count(cluster, rows, recovery) if recovery else 0
            outcome["finished_on_surviving_workers"] = count
            passed = passed and count > 0
        outcome["passed"] = passed
        return outcome
    finally:
        if original_args is not None:
            set_backend_args(cluster, original_args)
        write_rows(run / "timeline.csv", experiment.timeline, TIMELINE_FIELDS)
        write_json(run / "actions.json", experiment.actions)
        write_json(run / "events.json", cluster.events())


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scenario", choices=("kill", "scaledown", "redis"))
    parser.add_argument("--kubeconfig", type=Path, default=DEFAULT_KUBECONFIG)
    parser.add_argument("--burst", type=int, default=200)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--max-tokens", type=int, default=8)
    parser.add_argument("--timeout", type=float, default=180)
    args = parser.parse_args()
    if args.burst <= 0 or args.max_tokens <= 0 or not math.isfinite(args.timeout) or args.timeout <= 0:
        parser.error("burst, max-tokens and timeout must be positive")
    run = new_run(Path("results/local/e3") / args.scenario)
    print(run, flush=True)
    with local_session() as session:
        outcome = run_experiment(args, Cluster(args.kubeconfig), session, run)
    write_json(run / "outcome.json", outcome)
    print(json.dumps(outcome))
    return int(not outcome["passed"])


if __name__ == "__main__":
    raise SystemExit(main())
