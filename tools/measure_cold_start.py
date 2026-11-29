"""Profile a single job from zero worker replicas and retain the timing evidence."""

import argparse
import json
import math
import re
import subprocess
import time
from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import requests

from kube_local import Cluster, DEFAULT_KUBECONFIG, GATEWAY
from load_test import Row, git_sha, local_session, new_run, read_metrics, run_burst, write_json, write_rows
from smoke import TIMELINE_FIELDS, is_idle

JSON = dict[str, Any]
PHASE_FIELDS = ("phase", "name", "timestamp_ms", "duration_ms", "source")
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
MILLISECOND = timedelta(milliseconds=1)
DURATION_PART = re.compile(r"(\d+(?:\.\d+)?)(ms|µs|μs|us|ns|h|m|s)")
MILLIS_PER_UNIT = {
    "h": Decimal(3_600_000), "m": Decimal(60_000), "s": Decimal(1000), "ms": Decimal(1),
    "µs": Decimal("0.001"), "μs": Decimal("0.001"), "us": Decimal("0.001"),
    "ns": Decimal("0.000001"),
}
BACKEND_NAMES = ("backend", "ollama", "vllm", "sim")


def parse_timestamp_ms(stamp: str | None) -> int | None:
    if not stamp:
        return None
    parsed = datetime.fromisoformat(stamp)
    if parsed.year == 1 or parsed.tzinfo is None:
        return None
    return (parsed - EPOCH) // MILLISECOND


def event_timestamp_ms(event: JSON) -> int | None:
    candidates = (
        event.get("series", {}).get("lastObservedTime"),
        event.get("lastTimestamp"),
        event.get("deprecatedLastTimestamp"),
        event.get("eventTime"),
        event.get("firstTimestamp"),
        event.get("metadata", {}).get("creationTimestamp"),
    )
    for stamp in candidates:
        if (parsed := parse_timestamp_ms(stamp)) is not None:
            return parsed
    return None


def image_pull_ms(message: str) -> int | None:
    if "already present on machine" in message:
        return 0
    match = re.search(r"\sin (\S+)", message)
    if match is None:
        return None
    duration = match[1]
    parts = DURATION_PART.findall(duration)
    if "".join(value + unit for value, unit in parts) != duration:
        return None
    # Go's duration has finer precision than the experiment's millisecond table.
    return int(sum(Decimal(value) * MILLIS_PER_UNIT[unit] for value, unit in parts))


def entry_time(events: Sequence[JSON], reason: str) -> int | None:
    return min((at for event in events if event.get("reason") == reason
                and (at := event_timestamp_ms(event)) is not None), default=None)


def pull_evidence(events: Sequence[JSON]) -> tuple[int | None, int | None]:
    latest: dict[str, tuple[int, int | None]] = {}
    for event in events:
        if event.get("reason") != "Pulled" or (at := event_timestamp_ms(event)) is None:
            continue
        reference = event.get("involvedObject", event.get("regarding", {}))
        name = reference.get("fieldPath") or event.get("message", event.get("note", ""))
        message = event.get("message", event.get("note", ""))
        if name not in latest or at >= latest[name][0]:
            latest[name] = (at, image_pull_ms(message))
    if not latest:
        return None, None
    durations = [duration for _, duration in latest.values()]
    total = None if None in durations else sum(d for d in durations if d is not None)
    return max(at for at, _ in latest.values()), total


def container_statuses(pod: JSON) -> list[JSON]:
    status = pod.get("status", {})
    return status.get("initContainerStatuses", []) + status.get("containerStatuses", [])


def backend_started_ms(pod: JSON) -> int | None:
    for status in container_statuses(pod):
        if status["name"] in BACKEND_NAMES:
            state = status.get("state", {})
            record = state.get("running", state.get("terminated", {}))
            return parse_timestamp_ms(record.get("startedAt"))
    return None


def node_ready_ms(node: JSON | None) -> int | None:
    for condition in (node or {}).get("status", {}).get("conditions", []):
        if condition["type"] == "Ready" and condition["status"] == "True":
            return parse_timestamp_ms(condition.get("lastTransitionTime"))
    return None


def millis(value: str | int | None) -> int | None:
    return int(value) if value is not None and value != "" else None


def build_phases(
    job: Row, pod: JSON, pod_events: Sequence[JSON], activation: tuple[int | None, str],
    ready: int | None, node: JSON | None = None,
) -> list[Row]:
    pulled_at, pull_duration = pull_evidence(pod_events)
    phases = [
        ("Job enqueued", millis(job.get("enqueued_at")), None, "Redis job.enqueued_at"),
        ("KEDA activated workers", activation[0], None, activation[1]),
        ("Worker pod created", parse_timestamp_ms(pod.get("metadata", {}).get("creationTimestamp")),
         None, "Kubernetes pod creationTimestamp"),
        ("Cluster autoscaler triggered", entry_time(pod_events, "TriggeredScaleUp") if node is not None else None,
         None, "Pod event"),
        ("Worker node Ready", node_ready_ms(node), None, "Kubernetes node Ready condition"),
        ("Container images available", pulled_at, pull_duration, "Pod Pulled events"),
        ("Backend container started", backend_started_ms(pod), None, "Kubernetes pod container status"),
        ("Backend ready", ready, None, "Redis worker.backend_ready_at"),
        ("First token", millis(job.get("first_token_at")), None, "Redis job.first_token_at"),
        ("Job finished", millis(job.get("finished_at")), None, "Redis job.finished_at"),
    ]
    return [{"phase": f"T{index}", "name": name, "timestamp_ms": stamp,
             "duration_ms": duration, "source": source if stamp is not None else None}
            for index, (name, stamp, duration, source) in enumerate(phases)]


def elapsed_ms(start: int | None, end: int | None) -> int | None:
    return end - start if start is not None and end is not None and end >= start else None


def phase_summary(phases: Sequence[Row]) -> dict[str, int | None]:
    rows = {row["phase"]: row for row in phases}

    def timestamp(phase: str) -> int | None:
        return millis(rows[phase]["timestamp_ms"])

    return {
        "node_provisioning_ms": elapsed_ms(timestamp("T2"), timestamp("T4")),
        "image_pull_ms": millis(rows["T5"]["duration_ms"]),
        "model_load_ms": elapsed_ms(timestamp("T6"), timestamp("T7")),
        "cold_to_first_token_ms": elapsed_ms(timestamp("T0"), timestamp("T8")),
    }


class GkeCluster(Cluster):
    """Use explicitly selected Kubernetes credentials and a Redis pod."""

    def __init__(self, kubeconfig: Path, context: str, namespace: str, redis_pod: str) -> None:
        super().__init__(kubeconfig)
        self.context = context
        self.namespace = namespace
        self.redis_pod = redis_pod

    def run(self, *args: str, timeout: float = 15) -> str:
        return subprocess.check_output(
            ["kubectl", "--kubeconfig", str(self.kubeconfig), "--context", self.context,
             "--namespace", self.namespace, *args],
            text=True, timeout=timeout,
        ).strip()

    def redis(self, *args: str) -> str:
        return self.run("exec", self.redis_pod, "--", "redis-cli", "--raw", *args)

    def settings(self) -> JSON:
        spec = self.deployment()["spec"]["template"]["spec"]
        containers = spec.get("initContainers", []) + spec["containers"]
        worker = next(item for item in containers if item["name"] == "worker")
        env = {item["name"]: item.get("value") for item in worker["env"]
               if item["name"] in {"BACKEND_KIND", "MODEL"}}
        return {
            "git_sha": git_sha(), "env": "gke", "context": self.context, "namespace": self.namespace,
            "backend": env.get("BACKEND_KIND"), "model": env.get("MODEL"),
            "images": {item["name"]: item["image"] for item in containers},
            "image_digest": {},
            "keda": self.data("get", "scaledobject", "worker")["spec"],
        }


class Observation:
    def __init__(self, cluster: Cluster, clock: Callable[[], int] = time.time_ns) -> None:
        self.cluster = cluster
        self.clock = clock
        self.timeline: list[dict[str, int]] = []
        self.pods: dict[str, JSON] = {}

    def sample(self) -> dict[str, int]:
        deployment = self.cluster.deployment()
        pods = self.cluster.workers()
        for pod in pods:
            self.pods[pod["metadata"]["name"]] = pod
        sample = {
            "observed_at_ms": self.clock() // 1_000_000, "desired": deployment["spec"]["replicas"],
            "ready": deployment["status"].get("readyReplicas", 0), "pods": len(pods),
        }
        self.timeline.append(sample)
        return sample


def wait_idle(
    observer: Observation, selector: str | None, timeout: float,
    clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep,
) -> None:
    deadline = clock() + timeout
    while clock() < deadline:
        idle = is_idle(observer.sample())
        if idle and (selector is None or not observer.cluster.data("get", "nodes", "-l", selector)["items"]):
            return
        sleep(min(0.5, max(0, deadline - clock())))
    raise TimeoutError("Worker replicas, pods, or worker-pool nodes did not reach zero")


def activation_evidence(
    timeline: Sequence[dict[str, int]], events: Sequence[JSON], enqueued_at: int | None,
) -> tuple[int | None, str]:
    if enqueued_at is None:
        return None, ""
    observed = next((sample["observed_at_ms"] for sample in timeline
                     if sample["desired"] > 0 and sample["observed_at_ms"] >= enqueued_at), None)
    if observed is None:
        return None, ""
    for event in events:
        reference = event.get("involvedObject", event.get("regarding", {}))
        target = reference.get("name")
        reason = event.get("reason")
        if not ((target == "worker" and reason in {"KEDAScaleTargetActivated", "ScalingReplicaSet"})
                or (target == "keda-hpa-worker" and reason == "SuccessfulRescale")):
            continue
        message = event.get("message", event.get("note", ""))
        if reason == "ScalingReplicaSet" and " from 0 to " not in message:
            continue
        at = event_timestamp_ms(event)
        if at is not None and enqueued_at <= at <= observed:
            return at, f"Kubernetes {reason} event"
    return observed, "First sampled deployment with desired replicas above zero"


def pod_events(events: Sequence[JSON], pod: JSON) -> list[JSON]:
    metadata = pod.get("metadata", {})
    uid = metadata.get("uid")
    if not uid:
        return []
    return [event for event in events
            if event.get("involvedObject", event.get("regarding", {})).get("uid") == uid]


def redis_evidence(cluster: Cluster, row: Row) -> JSON:
    job_id = row["job_id"]
    worker = cluster.redis("HGET", f"job:{job_id}", "worker")
    job = {
        field: millis(cluster.redis("HGET", f"job:{job_id}", field))
        for field in ("enqueued_at", "first_token_at", "finished_at")
    }
    output_bytes = int(cluster.redis("HSTRLEN", f"job:{job_id}", "output"))
    if output_bytes == 0:
        job["first_token_at"] = None
    started_at = millis(cluster.redis("HGET", f"worker:{worker}", "started_at")) if worker else None
    ready_at = millis(cluster.redis("HGET", f"worker:{worker}", "backend_ready_at")) if worker else None
    return {"job": job, "job_id": job_id, "worker": worker, "output_bytes": output_bytes,
            "worker_started_at": started_at, "worker_backend_ready_at": ready_at}


def pod_record(pod: JSON) -> JSON:
    metadata = pod.get("metadata", {})
    return {
        "metadata": {key: metadata.get(key) for key in ("name", "uid", "creationTimestamp")},
        "node": pod.get("spec", {}).get("nodeName"),
        "containers": [
            {"name": item["name"], "imageID": item.get("imageID"),
             "startedAt": next((state.get("startedAt") for state in item.get("state", {}).values()
                                if state.get("startedAt")), None)}
            for item in container_statuses(pod)
        ],
    }


def print_phases(phases: Sequence[Row], outcome: JSON) -> None:
    print(f"{'Phase':<6} {'Name':<30} {'Time (ms UTC)':>15} {'Duration (ms)':>15}")
    for row in phases:
        stamp = row["timestamp_ms"] if row["timestamp_ms"] is not None else ""
        duration = row["duration_ms"] if row["duration_ms"] is not None else ""
        print(f"{row['phase']:<6} {row['name']:<30} {stamp:>15} {duration:>15}")
    print(json.dumps(outcome, sort_keys=True))


def capture_profile(
    observer: Observation, run: Path, args: argparse.Namespace, session: requests.Session,
) -> tuple[list[Row], list[Row], dict[str, str]]:
    selector = args.worker_node_selector if args.environment == "gke" else None
    wait_idle(observer, selector, args.idle_timeout)
    observer.timeline = observer.timeline[-1:]
    observer.pods = {}
    cluster = observer.cluster
    initial_events = cluster.events()["items"]
    existing = {item["metadata"]["uid"]: item["metadata"].get("resourceVersion")
                for item in initial_events}
    rows = run_burst(session, args.gateway, run, 1, args.seed, args.max_tokens, args.timeout,
                     observe=lambda _rows: observer.sample())
    events = cluster.events()
    write_json(run / "events.json", events)
    write_rows(run / "timeline.csv", observer.timeline, TIMELINE_FIELDS)
    if not rows or rows[0]["status"] != "done":
        return rows, [], {}
    raw = redis_evidence(cluster, rows[0])
    write_json(run / "redis-timestamps.json", raw)
    pod = observer.pods.get(raw["worker"], {})
    write_json(run / "pod.json", pod_record(pod))
    related = pod_events(events["items"], pod)
    node = gke_node(cluster, pod, run) if selector is not None else None
    fresh_events = [item for item in events["items"]
                    if item["metadata"].get("resourceVersion") != existing.get(item["metadata"]["uid"])]
    activation = activation_evidence(observer.timeline, fresh_events, raw["job"]["enqueued_at"])
    phases = build_phases(raw["job"], pod, related, activation, raw["worker_backend_ready_at"], node)
    image_ids = {item["name"]: item["imageID"] for item in container_statuses(pod) if item.get("imageID")}
    return rows, phases, image_ids


def gke_node(cluster: Cluster, pod: JSON, run: Path) -> JSON:
    name = pod.get("spec", {}).get("nodeName")
    node = cluster.data("get", "node", name) if name else {}
    write_json(run / "node.json", node)
    return node


def complete_profile(phases: Sequence[Row], measured: dict[str, int | None], gke: bool) -> bool:
    required = {"cold_to_first_token_ms", "model_load_ms", "image_pull_ms"}
    if gke:
        required.add("node_provisioning_ms")
    pending = {"T3", "T4"} if not gke else set()
    timestamps = {row["phase"]: millis(row["timestamp_ms"]) for row in phases}
    return (len(phases) == 10 and elapsed_ms(timestamps.get("T0"), timestamps.get("T1")) is not None
            and all(measured.get(key) is not None for key in required)
            and all(row["timestamp_ms"] is not None for row in phases if row["phase"] not in pending))


def run_profile(cluster: Cluster, run: Path, args: argparse.Namespace, session: requests.Session) -> bool:
    settings = {**cluster.settings(), "seed": args.seed, "max_tokens": args.max_tokens}
    try:
        read_metrics(session, f"{args.gateway}/healthz")
        rows, phases, image_ids = capture_profile(Observation(cluster), run, args, session)
        settings["image_digest"].update(image_ids)
        write_rows(run / "phases.csv", phases, PHASE_FIELDS)
        measured = phase_summary(phases) if phases else {}
        passed = complete_profile(phases, measured, args.environment == "gke")
        outcome = {"passed": passed, "job_id": rows[0]["job_id"] if rows else None,
                   "job_status": rows[0]["status"] if rows else None, **measured}
        write_json(run / "outcome.json", outcome)
        print_phases(phases, outcome)
        return passed
    finally:
        write_json(run / "settings.json", settings)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--environment", choices=("kind", "gke"), default="kind")
    parser.add_argument("--kubeconfig", type=Path)
    parser.add_argument("--context")
    parser.add_argument("--namespace")
    parser.add_argument("--redis-pod", default="redis-0")
    parser.add_argument("--worker-node-selector", default="pool=workers")
    parser.add_argument("--gateway")
    parser.add_argument("--results", type=Path)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--max-tokens", type=int, default=8)
    parser.add_argument("--timeout", type=float, default=180)
    parser.add_argument("--idle-timeout", type=float, default=120)
    args = parser.parse_args()
    if args.max_tokens <= 0 or any(not math.isfinite(t) or t <= 0 for t in (args.timeout, args.idle_timeout)):
        parser.error("max-tokens and timeouts must be finite and positive")
    if args.environment == "gke":
        if not all((args.kubeconfig, args.context, args.namespace, args.gateway)):
            parser.error("gke requires explicit --kubeconfig, --context, --namespace, and --gateway")
        cluster: Cluster = GkeCluster(args.kubeconfig, args.context, args.namespace, args.redis_pod)
    else:
        cluster = Cluster(args.kubeconfig or DEFAULT_KUBECONFIG)
        args.gateway = args.gateway or GATEWAY
    folder = "local" if args.environment == "kind" else "gke"
    run = new_run(args.results or Path("results") / folder / "e1")
    print(run, flush=True)
    with local_session() as session:
        return int(not run_profile(cluster, run, args, session))


if __name__ == "__main__":
    raise SystemExit(main())
