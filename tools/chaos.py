"""Exercise a worker fault on kind or GKE and record each accepted job."""

import argparse
import json
import math
import random
import re
import shlex
import subprocess
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import redis
import requests

from kube_local import Cluster, DEFAULT_KUBECONFIG, GATEWAY
from load_test import GKE_GATEWAY, TIMINGS, Row, TERMINAL, local_session, new_run, run_burst
from load_test import summarize, write_json, write_rows
from measure_cold_start import GkeCluster
from smoke import TIMELINE_FIELDS, is_idle, read_sample

PAUSE = "autoscaling.keda.sh/paused-replicas"
GKE_CONTEXT = re.compile(r"gke_([a-z][a-z0-9-]*)_([a-z][a-z0-9-]*)_([a-z][a-z0-9-]*)")
REDIS_FIELDS = ("status", "attempts", *TIMINGS, "duplicate_completions")
REDIS_POLL_SECONDS = 1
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
    interval: float = 0.5,
) -> None:
    deadline = clock() + timeout
    while clock() < deadline:
        if condition():
            return
        sleep(max(0, min(interval, deadline - clock())))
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


def redis_snapshot(client: redis.Redis, ids: Sequence[str]) -> tuple[list[Row], int]:
    if not ids:
        return [], 0
    with client.pipeline(transaction=False) as pipe:
        for job_id in ids:
            pipe.hmget(f"job:{job_id}", REDIS_FIELDS)
        values = pipe.execute()
    rows: list[Row] = []
    duplicates = 0
    for job_id, (status, *fields, count) in zip(ids, values, strict=True):
        row: Row = {"job_id": job_id, "status": status if status is not None else "lost"}
        rows.append({**row, **{name: int(value) if value is not None else None
                              for name, value in zip(REDIS_FIELDS[1:-1], fields, strict=True)}})
        duplicates += int(count or 0)
    return rows, duplicates


def collect_redis_jobs(
    client: redis.Redis, ids: Sequence[str], timeout: float, observe: Callable[[list[Row]], None],
    clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep,
) -> list[Row]:
    rows: list[Row] = [{"job_id": job_id, "status": "unresolved"} for job_id in ids]
    deadline = clock() + timeout
    while ids and clock() < deadline:
        try:
            rows, _ = redis_snapshot(client, ids)
        except (redis.ConnectionError, redis.TimeoutError):
            sleep(max(0, min(REDIS_POLL_SECONDS, deadline - clock())))
            continue
        if all(row["status"] in TERMINAL for row in rows):
            break
        observe(rows)
        sleep(max(0, min(REDIS_POLL_SECONDS, deadline - clock())))
    return rows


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


def node_delete_command(cluster: GkeCluster, pod: dict[str, Any]) -> list[str]:
    identity = GKE_CONTEXT.fullmatch(cluster.context)
    name = pod.get("spec", {}).get("nodeName")
    if identity is None or not isinstance(name, str) or not re.fullmatch(r"[a-z][a-z0-9-]*", name):
        raise RuntimeError("Cannot identify a GKE worker node from the selected context and pod")
    project, zone, cluster_name = identity.groups()
    node = cluster.data("get", "node", name)
    labels = node["metadata"].get("labels", {})
    if (labels.get("pool") != "workers" or labels.get("cloud.google.com/gke-nodepool") != "workers"
            or not name.startswith(f"gke-{cluster_name}-workers-")
            or node["spec"].get("providerID") != f"gce://{project}/{zone}/{name}"):
        raise RuntimeError(f"Refusing to delete unverified GKE worker node {name}")
    return ["gcloud", "compute", "instances", "delete", name, f"--project={project}",
            f"--zone={zone}", "--quiet"]


def execute_delete(command: Sequence[str]) -> None:
    subprocess.run(command, check=True, timeout=120)


class GkeExperiment(Experiment):
    def __init__(
        self, cluster: GkeCluster, scenario: str, seed: int,
        clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep,
        *, confirm: bool = False, execute: Callable[[Sequence[str]], None] = execute_delete,
    ) -> None:
        super().__init__(cluster, scenario, seed, clock, sleep)
        self.cluster = cluster
        self.confirm = confirm
        self.execute = execute

    def observe(self, rows: list[Row]) -> None:
        open_jobs = sum(row["status"] not in TERMINAL for row in rows)
        if not open_jobs or (self.scenario != "kill" and self.actions):
            return
        if self.next_kill is not None and self.clock() < self.next_kill:
            return
        pods = ready_pods(self.cluster.workers())
        if not pods:
            return
        if self.scenario == "kill":
            if self.next_kill is None:
                self.next_kill = self.clock()
            self.kill(pods, open_jobs)
        elif self.scenario == "scaledown":
            self.scale_down(open_jobs)
        elif self.scenario == "node-delete":
            self.delete_node(self.rng.choice(pods), open_jobs)

    def scale_down(self, open_jobs: int) -> None:
        scaler = self.cluster.data("get", "scaledobject", "worker")
        if any(key.startswith("autoscaling.keda.sh/paused")
               for key in scaler["metadata"].get("annotations", {})):
            raise RuntimeError("Clear the ScaledObject pause before starting a chaos run")
        try:
            self.cluster.run("annotate", "scaledobject/worker", f"{PAUSE}=0")
        except (TimeoutError, subprocess.TimeoutExpired, KeyboardInterrupt):
            self.restore_scaling()
            raise
        try:
            deadline = self.clock() + 30
            self.record("zero_requested", open_jobs=open_jobs)
            try:
                self.cluster.run("wait", "deployment/worker", "--for=jsonpath={.spec.replicas}=0",
                                 "--timeout=30s", timeout=30)
            except (TimeoutError, subprocess.TimeoutExpired) as error:
                raise TimeoutError("KEDA did not request zero replicas within 30 seconds") from error
            self.record("zero_reached")
            self.sleep(max(0, deadline - self.clock()))
        finally:
            self.restore_scaling()

    def restore_scaling(self) -> None:
        for attempt in range(3):
            try:
                scaler = self.cluster.data("get", "scaledobject", "worker")
                if scaler["metadata"].get("annotations", {}).get(PAUSE) == "0":
                    self.cluster.run("annotate", "scaledobject/worker", f"{PAUSE}-")
                self.record("scaling_restored")
                return
            except (OSError, subprocess.SubprocessError):
                if attempt == 2:
                    raise
                self.sleep(1)

    def delete_node(self, pod: dict[str, Any], open_jobs: int) -> None:
        command = node_delete_command(self.cluster, pod)
        printable = shlex.join(command)
        print(printable, flush=True)
        if self.confirm:
            self.execute(command)
        self.record("node_deleted" if self.confirm else "node_delete_preview",
                    command=printable, open_jobs=open_jobs)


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


def run_gke_experiment(
    args: argparse.Namespace, cluster: GkeCluster, client: redis.Redis,
    session: requests.Session, run: Path,
) -> dict[str, Any]:
    experiment = GkeExperiment(cluster, args.scenario, args.seed, confirm=args.confirm_node_delete)
    settings = cluster.settings()
    scaler = cluster.data("get", "scaledobject", "worker")
    if any(key.startswith("autoscaling.keda.sh/paused")
           for key in scaler["metadata"].get("annotations", {})):
        raise RuntimeError("Clear the ScaledObject pause before starting a chaos run")
    gateway = args.gateway or GKE_GATEWAY
    write_json(run / "settings.json", {**settings, "seed": args.seed, "burst": args.burst,
               "max_tokens": args.max_tokens, "scenario": args.scenario, "redis_port": args.redis_port,
               "confirm_node_delete": args.confirm_node_delete})

    def observe(rows: list[Row]) -> None:
        if experiment.error is None:
            try:
                experiment.observe(rows)
            except (OSError, RuntimeError, subprocess.SubprocessError) as error:
                experiment.error = str(error)
                experiment.record("fault_error", error=experiment.error)

    errors: list[str] = []

    def collect(
        ids: Sequence[str], timeout: float, on_poll: Callable[[list[Row]], None],
    ) -> list[Row]:
        try:
            return collect_redis_jobs(client, ids, timeout, on_poll)
        except (redis.RedisError, ValueError) as error:
            errors.append(f"Unable to read Redis job status: {error}")
            return [{"job_id": job_id, "status": "unresolved"} for job_id in ids]

    rows = run_burst(session, gateway, run, args.burst, args.seed, args.max_tokens, args.timeout,
                     observe=observe, collect=collect)
    counts = summarize(rows)
    if experiment.error:
        errors.append(experiment.error)
    if not counts["unresolved"]:
        try:
            wait_for(lambda: is_idle(experiment.sample()), "GKE workers did not finish draining",
                     args.drain_timeout, interval=5)
        except (OSError, subprocess.SubprocessError) as error:
            errors.append(str(error))
    duplicates = None
    try:
        _, duplicates = redis_snapshot(client, [str(row["job_id"]) for row in rows])
    except (redis.RedisError, ValueError) as error:
        errors.append(f"Unable to read Redis duplicate completions: {error}")
    write_rows(run / "timeline.csv", experiment.timeline, TIMELINE_FIELDS)
    write_json(run / "actions.json", experiment.actions)
    outcome = {**counts, "duplicates": duplicates, "errors": errors,
               "dry_run": args.scenario == "node-delete" and not args.confirm_node_delete}
    return {**outcome, "passed": counts["done"] == args.burst and bool(experiment.actions) and not errors}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scenario", choices=("kill", "scaledown", "redis", "node-delete"))
    parser.add_argument("--environment", choices=("kind", "gke"), default="kind")
    parser.add_argument("--kubeconfig", type=Path)
    parser.add_argument("--context")
    parser.add_argument("--namespace", default="s2z")
    parser.add_argument("--gateway", help="GKE gateway URL (default: http://127.0.0.1:28080)")
    parser.add_argument("--redis-port", type=int, default=26379)
    parser.add_argument("--confirm-node-delete", action="store_true")
    parser.add_argument("--burst", type=int, default=200)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--max-tokens", type=int, default=8)
    parser.add_argument("--timeout", type=float)
    parser.add_argument("--drain-timeout", type=float, default=900)
    args = parser.parse_args()
    gke = args.environment == "gke"
    if args.timeout is None:
        args.timeout = 1200 if gke else 180
    if args.burst <= 0 or args.max_tokens <= 0 or any(
        not math.isfinite(value) or value <= 0 for value in (args.timeout, args.drain_timeout)
    ):
        parser.error("burst, max-tokens and timeout must be positive")
    if args.confirm_node_delete and (not gke or args.scenario != "node-delete"):
        parser.error("--confirm-node-delete requires GKE node-delete")
    if gke:
        if args.scenario == "redis":
            parser.error("the Redis restart scenario requires kind")
        if not args.kubeconfig or not args.context or not GKE_CONTEXT.fullmatch(args.context):
            parser.error("GKE requires --kubeconfig and --context gke_PROJECT_ZONE_CLUSTER")
        if not 1 <= args.redis_port <= 65535:
            parser.error("--redis-port must be in 1..65535")
    elif args.scenario == "node-delete":
        parser.error("node-delete requires GKE")

    run = new_run(Path("results") / ("gke" if gke else "local") / "e3" / args.scenario)
    print(run, flush=True)
    with local_session() as session:
        if gke:
            cluster = GkeCluster(args.kubeconfig, args.context, args.namespace, "redis-0")
            with redis.Redis(host="127.0.0.1", port=args.redis_port, db=0, decode_responses=True,
                             socket_connect_timeout=2, socket_timeout=2) as client:
                outcome = run_gke_experiment(args, cluster, client, session, run)
        else:
            outcome = run_experiment(args, Cluster(args.kubeconfig or DEFAULT_KUBECONFIG), session, run)
    write_json(run / "outcome.json", outcome)
    print(json.dumps(outcome))
    return int(not outcome["passed"])


if __name__ == "__main__":
    raise SystemExit(main())
