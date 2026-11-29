"""Verify that the idle kind deployment processes a burst and returns to zero."""

import argparse
import json
import math
import time
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event

import requests

from kube_local import Cluster, DEFAULT_KUBECONFIG, GATEWAY
from load_test import local_session, new_run, read_metrics, run_burst, summarize, write_json, write_rows

TIMELINE_FIELDS = ("observed_at_ms", "desired", "ready", "pods")
SAMPLE_INTERVAL = 0.25


def is_idle(sample: dict[str, int]) -> bool:
    return sample["desired"] == sample["ready"] == sample["pods"] == 0


def evaluate(
    timeline: Sequence[dict[str, int]], enqueue_ms: int | None,
    polling_seconds: int, observation_ms: int,
) -> dict[str, bool | int | None]:
    first_active = next((sample for sample in timeline if sample["desired"] > 0), None)
    activation_ms = (
        first_active["observed_at_ms"] - enqueue_ms
        if first_active is not None and enqueue_ms is not None else None
    )
    initially_idle = bool(timeline and is_idle(timeline[0]))
    peak_desired = max((sample["desired"] for sample in timeline), default=0)
    peak_ready = max((sample["ready"] for sample in timeline), default=0)
    returned_to_zero = first_active is not None and is_idle(timeline[-1])
    activated_within_poll = (
        activation_ms is not None
        and 0 <= activation_ms <= polling_seconds * 1000 + observation_ms
    )
    return {
        "initially_idle": initially_idle,
        "peak_desired": peak_desired,
        "peak_ready": peak_ready,
        "activation_ms": activation_ms,
        "activation_timestamp_uncertainty_ms": observation_ms,
        "activated_within_poll": activated_within_poll,
        "returned_to_zero": returned_to_zero,
        "passed": initially_idle and activated_within_poll and peak_ready > 0 and returned_to_zero,
    }


def read_sample(cluster: Cluster, clock: Callable[[], int] = time.time_ns) -> dict[str, int]:
    deployment = cluster.deployment()
    return {"observed_at_ms": clock() // 1_000_000,
            "desired": deployment["spec"]["replicas"],
            "ready": deployment["status"].get("readyReplicas", 0),
            "pods": len(cluster.workers())}


def observe(
    cluster: Cluster, initial: dict[str, int], stop: Event, returned: Event,
) -> list[dict[str, int]]:
    timeline = [initial]
    activated = False
    while not stop.wait(SAMPLE_INTERVAL):
        sample = read_sample(cluster)
        timeline.append(sample)
        activated = activated or sample["desired"] > 0
        if activated and is_idle(sample):
            returned.set()
    return timeline


def activation_uncertainty(timeline: Sequence[dict[str, int]]) -> int:
    for previous, current in zip(timeline, timeline[1:]):
        if current["desired"] > 0:
            return current["observed_at_ms"] - previous["observed_at_ms"]
    return 0


def run_smoke(
    cluster: Cluster, session: requests.Session, gateway: str, run: Path, burst: int,
    seed: int, max_tokens: int, timeout: float, polling_seconds: int, cooldown: int,
) -> dict[str, bool | int | None]:
    initial = read_sample(cluster)
    if not is_idle(initial):
        write_rows(run / "timeline.csv", [initial], TIMELINE_FIELDS)
        raise RuntimeError("Smoke run requires an idle worker deployment and no worker pods")
    stop, returned = Event(), Event()
    with ThreadPoolExecutor(max_workers=1) as executor:
        watch = executor.submit(observe, cluster, initial, stop, returned)
        try:
            rows = run_burst(session, gateway, run, burst, seed, max_tokens, timeout)
            returned_in_time = bool(rows) and returned.wait(cooldown + 60)
        finally:
            stop.set()
            timeline = watch.result()
            write_rows(run / "timeline.csv", timeline, TIMELINE_FIELDS)
    first_enqueue = min((int(stamp) for row in rows
                         if (stamp := row.get("enqueued_at")) is not None), default=None)
    outcome = evaluate(timeline, first_enqueue, polling_seconds, activation_uncertainty(timeline))
    jobs = summarize(rows)
    return {**outcome, **jobs,
            "passed": bool(outcome["passed"] and returned_in_time and jobs["done"] == burst)}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kubeconfig", type=Path, default=DEFAULT_KUBECONFIG)
    parser.add_argument("--gateway", default=GATEWAY)
    parser.add_argument("--results", type=Path, default=Path("results/local/smoke"))
    parser.add_argument("--burst", type=int, default=50)
    parser.add_argument("--max-tokens", type=int, default=8)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--timeout", type=float, default=120)
    args = parser.parse_args()
    if args.burst <= 0 or args.max_tokens <= 0 or not math.isfinite(args.timeout) or args.timeout <= 0:
        parser.error("burst, max-tokens and timeout must be positive")
    cluster = Cluster(args.kubeconfig)
    run = new_run(args.results)
    print(run, flush=True)
    settings = cluster.settings()
    write_json(run / "settings.json", {**settings, "seed": args.seed, "burst": args.burst,
                                       "max_tokens": args.max_tokens})
    try:
        with local_session() as session:
            read_metrics(session, f"{args.gateway}/healthz")
            result = run_smoke(cluster, session, args.gateway, run, args.burst, args.seed,
                               args.max_tokens, args.timeout, settings["keda"]["pollingInterval"],
                               settings["keda"]["cooldownPeriod"])
    finally:
        write_json(run / "events.json", cluster.events())
    write_json(run / "outcome.json", result)
    print(json.dumps(result))
    return int(not result["passed"])


if __name__ == "__main__":
    raise SystemExit(main())
