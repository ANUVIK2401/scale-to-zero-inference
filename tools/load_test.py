"""Submit seeded inference jobs and retain a record of each accepted job."""

import argparse
import csv
import json
import math
import random
import subprocess
import time
from collections import Counter
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from threading import Event
from urllib.parse import urlsplit
from uuid import uuid4

import requests

TIMINGS = ("created_at", "enqueued_at", "claimed_at", "first_token_at", "finished_at")
FIELDS = ("job_id", "status", "attempts", *TIMINGS)
TERMINAL = {"done", "failed", "dead", "lost"}
Row = dict[str, str | int | None]
METRICS_FIELDS = ("observed_at_ms", "desired", "ready", "pods", "worker_nodes")
SCALE_SAMPLE_INTERVAL = 0.5
GKE_GATEWAY = "http://127.0.0.1:28080"


def local_session() -> requests.Session:
    session = requests.Session()
    session.trust_env = False
    return session


def submit_jobs(
    session: requests.Session, gateway: str, count: int, seed: int, run: str,
    max_tokens: int, on_accept: Callable[[str], None] = lambda job_id: None,
) -> list[str]:
    if count < 0 or max_tokens <= 0:
        raise ValueError("Burst must be nonnegative and max_tokens must be positive")
    rng = random.Random(seed)
    ids: dict[str, None] = {}
    for index in range(count):
        payload = {
            "messages": [{"role": "user", "content": f"Name a color. Sample {rng.randrange(10000)}."}],
            "max_tokens": max_tokens,
            "temperature": 0,
        }
        response = session.post(f"{gateway}/v1/jobs", json=payload,
                                headers={"Idempotency-Key": f"{run}-{index}"}, timeout=5)
        response.raise_for_status()
        if response.status_code != 202:
            raise ValueError(f"Expected HTTP 202, got {response.status_code}")
        job_id = response.json()["job_id"]
        if not isinstance(job_id, str) or not job_id:
            raise ValueError("Missing job ID in accepted response")
        if job_id in ids:
            raise ValueError(f"Duplicate job ID: {job_id}")
        ids[job_id] = None
        on_accept(job_id)
    return list(ids)


def read_job(session: requests.Session, gateway: str, job_id: str, timeout: float = 2) -> Row:
    response = session.get(f"{gateway}/v1/jobs/{job_id}", timeout=timeout)
    if response.status_code == 404:
        return {"job_id": job_id, "status": "lost"}
    response.raise_for_status()
    job = response.json()
    timings = job.get("timings", {})
    observed = {field: timings.get(field) for field in TIMINGS}
    if job["status"] == "done" and not job.get("output"):
        observed["first_token_at"] = None
    return {"job_id": job_id, "status": job["status"], "attempts": job.get("attempts"), **observed}


def collect_jobs(
    session: requests.Session, gateway: str, ids: Sequence[str], timeout: float,
    clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep,
    observe: Callable[[list[Row]], None] = lambda rows: None,
) -> list[Row]:
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("Collection timeout must be finite and positive")
    rows: dict[str, Row] = {
        job_id: {"job_id": job_id, "status": "unresolved"} for job_id in ids
    }
    pending = dict.fromkeys(ids)
    deadline = clock() + timeout
    while pending:
        for job_id in tuple(pending):
            remaining = deadline - clock()
            if remaining <= 0:
                return list(rows.values())
            try:
                row = read_job(session, gateway, job_id, min(2, remaining))
            except (requests.ConnectionError, requests.Timeout):
                continue
            except requests.HTTPError as error:
                if error.response is None or error.response.status_code < 500:
                    raise
                continue
            rows[job_id] = row
            if row["status"] in TERMINAL:
                del pending[job_id]
        observe(list(rows.values()))
        if pending:
            sleep(max(0, min(0.25, deadline - clock())))
    return list(rows.values())


def summarize(rows: Sequence[Row]) -> dict[str, int]:
    counts = Counter(row["status"] for row in rows)
    return {"jobs": len(rows), **{status: counts[status] for status in sorted(TERMINAL)},
            "unresolved": sum(count for status, count in counts.items() if status not in TERMINAL)}


def counter(metrics: str, name: str) -> int:
    return sum(int(float(parts[1])) for line in metrics.splitlines()
               if (parts := line.split()) and parts[0].split("{", 1)[0] == name)


def read_metrics(session: requests.Session, url: str) -> str:
    response = session.get(url, timeout=5)
    response.raise_for_status()
    return response.text


def new_run(root: Path) -> Path:
    run = root / f"{datetime.now(UTC):%Y%m%dT%H%M%SZ}-{uuid4().hex[:8]}"
    run.mkdir(parents=True)
    return run


def write_json(path: Path, data: object) -> None:
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")


def write_rows(path: Path, rows: Sequence[Row], fields: Sequence[str] = FIELDS) -> None:
    with path.open("w", newline="") as output:
        writer = csv.DictWriter(output, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def git_sha() -> str:
    return subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()


def run_burst(
    session: requests.Session, gateway: str, run: Path, count: int, seed: int,
    max_tokens: int, timeout: float, observe: Callable[[list[Row]], None] = lambda rows: None,
    *, run_id: str | None = None,
    collect: Callable[[Sequence[str], float, Callable[[list[Row]], None]], list[Row]] | None = None,
) -> list[Row]:
    ids: list[str] = []
    with (run / "accepted.csv").open("w", newline="") as output:
        writer = csv.writer(output)
        writer.writerow(["job_id"])

        def record(job_id: str) -> None:
            ids.append(job_id)
            writer.writerow([job_id])
            output.flush()

        try:
            submit_jobs(session, gateway, count, seed, run_id or run.name, max_tokens, record)
        except (requests.RequestException, ValueError, KeyError) as error:
            write_json(run / "submission_error.json", {"accepted": len(ids), "error": str(error)})
    rows = (collect(ids, timeout, observe) if collect is not None else
            collect_jobs(session, gateway, ids, timeout, observe=observe))
    write_rows(run / "jobs.csv", rows)
    return rows


def wait_for_sample(
    sample: Callable[[], dict[str, int]], predicate: Callable[[dict[str, int]], bool],
    timeout: float, stage: str, clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, int]:
    deadline = clock() + timeout
    while (remaining := deadline - clock()) > 0:
        measurement = sample()
        if predicate(measurement):
            return measurement
        sleep(min(SCALE_SAMPLE_INTERVAL, remaining))
    raise TimeoutError(f"Worker deployment did not reach the required replica state {stage}")


def run_burst_sequence(
    session: requests.Session, gateway: str, run: Path, args: argparse.Namespace,
    sample: Callable[[], dict[str, int]], clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, object]:
    from smoke import is_idle

    accepted: list[Row] = []
    measured: list[Row] = []
    checkpoints: dict[str, dict[str, int]] = {}
    outcome: dict[str, object] = {"passed": False}

    def phase(name: str, count: int) -> bool:
        directory = run / name
        directory.mkdir()
        accepted_file = directory / "accepted.csv"
        try:
            rows = run_burst(session, gateway, directory, count, args.seed, args.max_tokens,
                             args.timeout, run_id=f"{run.name}-{name}")
        finally:
            if accepted_file.is_file():
                with accepted_file.open() as evidence:
                    accepted.extend({"phase": name, "job_id": row["job_id"]}
                                    for row in csv.DictReader(evidence))
        if name != "warmup":
            measured.extend({**row, "phase": name} for row in rows)
        counts = summarize(rows)
        outcome[name] = counts
        return counts["done"] == count

    def checkpoint(name: str, predicate: Callable[[dict[str, int]], bool], stage: str) -> None:
        checkpoints[name] = wait_for_sample(sample, predicate, args.timeout, stage, clock, sleep)

    try:
        if not phase("warmup", 1):
            return outcome
        checkpoint("warm_before_submit", lambda row: row["ready"] > 0 and row["desired"] > 0,
                   "before the warm burst")
        if not phase("warm", args.burst):
            return outcome
        checkpoint("cold_before_submit", is_idle, "before the cold burst")
        if not phase("cold", args.burst):
            return outcome
        checkpoint("final_idle", is_idle, "after the cold burst")
        return {**outcome, "passed": True}
    finally:
        write_rows(run / "accepted.csv", accepted, ("phase", "job_id"))
        write_rows(run / "jobs.csv", measured, ("phase", *FIELDS))
        write_json(run / "checkpoints.json", checkpoints)


def watch_scale(
    sample: Callable[[], dict[str, int]], initial: dict[str, int], stop: Event,
) -> list[Row]:
    rows: list[Row] = [dict(initial)]
    while not stop.wait(SCALE_SAMPLE_INTERVAL):
        rows.append(dict(sample()))
    rows.append(dict(sample()))
    return rows


def compose_settings(session: requests.Session, args: argparse.Namespace) -> dict[str, object]:
    ollama = "http://127.0.0.1:11434/api"
    version = session.get(f"{ollama}/version", timeout=5)
    version.raise_for_status()
    tags = session.get(f"{ollama}/tags", timeout=5)
    tags.raise_for_status()
    model = next(model for model in tags.json()["models"] if model["name"] == args.model)
    images = subprocess.check_output(
        ["docker", "image", "inspect", "--format", "{{.Id}}",
         "s2z-gateway:dev", "s2z-worker:dev", "redis:7"], text=True,
    ).splitlines()
    return {"git_sha": git_sha(), "env": "local-compose", "backend": "ollama",
            "backend_version": version.json()["version"], "model": args.model,
            "model_digest": model["digest"], "image_digest": dict(zip(
                ("gateway", "worker", "redis"), images, strict=True)),
            "keda": None, "seed": args.seed, "burst": args.burst, "max_tokens": args.max_tokens}


def run_kind_sequence(args: argparse.Namespace) -> int:
    from kube_local import Cluster, GATEWAY
    from smoke import read_sample

    cluster = Cluster()
    run = new_run(args.results or Path("results/local/e5"))
    print(run, flush=True)
    write_json(run / "settings.json", {**cluster.settings(), "seed": args.seed, "burst": args.burst,
               "max_tokens": args.max_tokens, "scenario": "burst-idle-burst",
               "scale_sample_seconds": SCALE_SAMPLE_INTERVAL, "worker_node_selector": "pool=workers"})

    def sample() -> dict[str, int]:
        counts = read_sample(cluster)
        nodes = cluster.data("get", "nodes", "-l", "pool=workers")["items"]
        return {**counts, "worker_nodes": len(nodes)}

    stop = Event()
    initial = sample()
    with local_session() as session, ThreadPoolExecutor(max_workers=1) as executor:
        watch = executor.submit(watch_scale, sample, initial, stop)
        try:
            outcome = run_burst_sequence(session, args.gateway or GATEWAY, run, args, sample)
        except TimeoutError as error:
            outcome = {"passed": False, "error": str(error)}
        finally:
            stop.set()
            write_rows(run / "metrics.csv", watch.result(), METRICS_FIELDS)
    write_json(run / "outcome.json", outcome)
    print(json.dumps(outcome))
    return int(outcome["passed"] is not True)


def run_kind(args: argparse.Namespace) -> int:
    from kube_local import Cluster, GATEWAY

    run = new_run(args.results or Path("results/local/load"))
    print(run, flush=True)
    settings = Cluster().settings()
    write_json(run / "settings.json", {**settings, "seed": args.seed, "burst": args.burst,
                                      "max_tokens": args.max_tokens})
    with local_session() as session:
        rows = run_burst(session, args.gateway or GATEWAY, run, args.burst, args.seed,
                         args.max_tokens, args.timeout)
    outcome = summarize(rows)
    write_json(run / "outcome.json", outcome)
    print(json.dumps(outcome))
    return int(outcome["done"] != args.burst)


def run_gke_sequence(
    session: requests.Session, gateway: str, run: Path, args: argparse.Namespace,
    sleep: Callable[[float], None],
) -> dict[str, object]:
    measured: list[Row] = []
    outcome: dict[str, object] = {"passed": False}
    run_id = uuid4().hex
    for phase in ("warm", "cold"):
        if phase == "cold":
            sleep(args.idle_seconds)
        directory = run / phase
        directory.mkdir()
        rows = run_burst(session, gateway, directory, args.burst, args.seed, args.max_tokens,
                         args.timeout, run_id=f"{run_id}-{phase}")
        measured.extend({**row, "phase": phase} for row in rows)
        write_rows(run / "jobs.csv", measured, ("phase", *FIELDS))
        outcome[phase] = counts = summarize(rows)
        if counts["done"] != args.burst:
            return outcome
    return {**outcome, "passed": True}


def run_gke(args: argparse.Namespace) -> int:
    run = args.out
    run.mkdir(parents=True)
    gateway = args.gateway or GKE_GATEWAY
    print(run, flush=True)
    write_json(run / "settings.json", {
        "git_sha": git_sha(), "env": "gke", "backend": "ollama", "model": args.model,
        # The gateway API does not expose deployed image digests or KEDA settings.
        "image_digest": None, "keda": None, "gateway": gateway, "seed": args.seed,
        "burst": args.burst, "max_tokens": args.max_tokens, "timeout_seconds": args.timeout,
        "scenario": "burst-idle-burst" if args.burst_idle_burst else "burst",
        "idle_seconds": args.idle_seconds if args.burst_idle_burst else None,
    })
    with local_session() as session:
        if args.burst_idle_burst:
            outcome = run_gke_sequence(session, gateway, run, args, time.sleep)
        else:
            rows = run_burst(session, gateway, run, args.burst, args.seed, args.max_tokens,
                             args.timeout, run_id=uuid4().hex)
            counts = summarize(rows)
            outcome = {**counts, "passed": counts["done"] == args.burst}
    write_json(run / "outcome.json", outcome)
    print(json.dumps(outcome))
    return int(not outcome["passed"])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    environments = parser.add_mutually_exclusive_group()
    environments.add_argument("--kind", action="store_true", help="run against the local kind deployment")
    environments.add_argument("--environment", choices=("compose", "kind", "gke"), default="compose")
    parser.add_argument("--burst-idle-burst", action="store_true",
                        help="measure two bursts with an idle interval on kind or GKE")
    parser.add_argument("--idle-seconds", type=float, help="GKE idle duration between bursts (default: 600)")
    parser.add_argument("--gateway")
    parser.add_argument("--worker-metrics", default="http://127.0.0.1:9090/metrics")
    destinations = parser.add_mutually_exclusive_group()
    destinations.add_argument("--results", type=Path)
    destinations.add_argument("--out", type=Path, help="new GKE run directory")
    parser.add_argument("--burst", type=int, required=True)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--max-tokens", type=int, default=8)
    parser.add_argument("--timeout", type=float, default=240)
    parser.add_argument("--model", default="qwen2.5:0.5b")
    args = parser.parse_args()
    if args.burst <= 0 or args.max_tokens <= 0 or not math.isfinite(args.timeout) or args.timeout <= 0:
        parser.error("burst, max-tokens and timeout must be positive")
    if args.environment == "gke":
        if args.out is None:
            parser.error("--environment gke requires --out")
        try:
            gateway = urlsplit(args.gateway or GKE_GATEWAY)
        except ValueError:
            parser.error("--gateway must be a valid HTTP or HTTPS URL")
        if (gateway.scheme not in {"http", "https"} or not gateway.hostname or
                gateway.username is not None or gateway.query or gateway.fragment):
            parser.error("--gateway must be an HTTP or HTTPS URL without credentials, query, or fragment")
        if args.idle_seconds is not None and (
            not args.burst_idle_burst or not math.isfinite(args.idle_seconds) or args.idle_seconds < 0
        ):
            parser.error("--idle-seconds must be finite and nonnegative and requires --burst-idle-burst")
        if args.idle_seconds is None:
            args.idle_seconds = 600
        try:
            return run_gke(args)
        except FileExistsError as error:
            parser.error(str(error))
    if args.out is not None or args.idle_seconds is not None:
        parser.error("--out and --idle-seconds require --environment gke")
    kind = args.kind or args.environment == "kind"
    if args.burst_idle_burst:
        if not kind:
            parser.error("--burst-idle-burst requires kind or GKE")
        return run_kind_sequence(args)
    if kind:
        return run_kind(args)
    with local_session() as session:
        run = new_run(args.results or Path("results/local/phase1"))
        print(run, flush=True)
        write_json(run / "settings.json", compose_settings(session, args))
        before = read_metrics(session, args.worker_metrics)
        if "worker_backend_ready_seconds " not in before:
            raise RuntimeError("Worker backend is not ready")
        rows = run_burst(session, args.gateway or "http://127.0.0.1:8080", run, args.burst, args.seed,
                         args.max_tokens, args.timeout)
        after = read_metrics(session, args.worker_metrics)
        (run / "worker-before.prom").write_text(before)
        (run / "worker-after.prom").write_text(after)
    name = "duplicate_completions_total"
    duplicates = counter(after, name) - counter(before, name)
    if duplicates < 0:
        raise RuntimeError("Worker duplicate counter reset during the run")
    outcome = {**summarize(rows), "duplicates": duplicates}
    write_json(run / "outcome.json", outcome)
    print(json.dumps(outcome))
    return int(outcome["done"] != args.burst)


if __name__ == "__main__":
    raise SystemExit(main())
