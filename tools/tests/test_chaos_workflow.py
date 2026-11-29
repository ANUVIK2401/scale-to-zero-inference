"""Exercise chaos evidence with an in-memory gateway and cluster."""

import csv
import json
import subprocess
import sys
from argparse import Namespace
from contextlib import nullcontext
from functools import partial
from pathlib import Path
from typing import Any, cast

import pytest
import redis
import requests

import chaos
import load_test
from kube_local import Cluster

ORIGINAL_ARGS = ["--mode", "random", "--time-to-first-token", "400ms"]
RESTART_MS = 500
JOBS = {
    "before": ("survivor", 499, 1, 2),
    "boundary": ("survivor", 500, 2, 3),
    "replaced": ("replacement", 501, 1, None),
}


def pod(name: str, uid: str, *, ready: bool = True, deleting: bool = False) -> dict[str, Any]:
    metadata = {"name": name, "uid": uid}
    if deleting:
        metadata["deletionTimestamp"] = "deleting"
    return {"metadata": metadata, "status": {"conditions": [
        {"type": "Ready", "status": "True" if ready else "False"},
    ]}}


class Clock:
    def __init__(self) -> None:
        self.seconds = 0.0

    def now(self) -> float:
        return self.seconds

    def advance(self, seconds: float) -> None:
        self.seconds += seconds


class ClusterStub:
    def __init__(self) -> None:
        self.calls: list[tuple[str, ...]] = []
        self.eval_calls: list[tuple[str, tuple[str, ...], tuple[str, ...]]] = []
        self.worker_reads = 0
        self.redis_reads = 0
        self.fail_restart = False
        self.annotations: dict[str, str] = {}

    def run(self, *args: str) -> str:
        self.calls.append(args)
        if args[:3] == ("delete", "pod", "redis-0") and self.fail_restart:
            raise subprocess.CalledProcessError(1, list(args), stderr="Redis delete failed")
        return ""

    def data(self, *args: str) -> dict[str, Any]:
        if args == ("get", "scaledobject", "worker"):
            return {"metadata": {"annotations": self.annotations}, "spec": {"maxReplicaCount": 2}}
        if args == ("get", "pod", "redis-0"):
            return pod("redis-0", "old")
        assert args == ("get", "pods", "-l", "app=redis")
        self.redis_reads += 1
        return {"items": [pod("redis-0", "old"), pod("redis-0", "new", ready=self.redis_reads > 1)]}

    def workers(self) -> list[dict[str, Any]]:
        self.worker_reads += 1
        # Keep a replacement name across the restart to distinguish pod UID from pod name.
        uid = "worker-old" if self.worker_reads == 1 else "worker-new"
        return [
            pod("replacement", uid),
            pod("deleting", "worker-deleting", deleting=True),
            pod("survivor", "worker-live"),
            pod("unready", "worker-unready", ready=False),
        ]

    def deployment(self) -> dict[str, Any]:
        return {"spec": {"template": {"spec": {
            "initContainers": [{"name": "backend", "args": ORIGINAL_ARGS}],
        }}}}

    def settings(self) -> dict[str, str]:
        return {"env": "local-kind", "backend": "llm-d-inference-sim"}

    def events(self) -> dict[str, list[dict[str, str]]]:
        return {"items": [{"reason": "Started"}]}

    def redis(self, command: str, program: str, key_count: str, *values: str) -> str:
        assert command == "EVAL"
        keys, arguments = values[:int(key_count)], values[int(key_count):]
        self.eval_calls.append((program, keys, arguments))
        selected = [JOBS[key.removeprefix("job:")] for key in keys]
        if not arguments:
            assert "'HGET', key, 'duplicate_completions'" in program
            assert "or 0" in program
            return str(sum(duplicates or 0 for _, _, _, duplicates in selected))
        assert "'HMGET', key, 'worker', 'finished_at', 'status'" in program
        assert "job[3] == 'done'" in program
        assert "tonumber(job[2]) >= since" in program
        after, *survivors = arguments
        return str(sum(worker in survivors and finished >= int(after)
                       for worker, finished, _, _ in selected))


def response(status: int, payload: dict[str, Any]) -> requests.Response:
    reply = requests.Response()
    reply.status_code = status
    reply._content = json.dumps(payload).encode()
    return reply


class GatewayStub:
    def __init__(self) -> None:
        self.accepted = iter(JOBS)
        self.polled: set[str] = set()

    def post(self, url: str, **_kwargs: Any) -> requests.Response:
        assert url == f"{chaos.GATEWAY}/v1/jobs"
        return response(202, {"job_id": next(self.accepted)})

    def get(self, url: str, **_kwargs: Any) -> requests.Response:
        job_id = url.rsplit("/", 1)[-1]
        if job_id not in self.polled:
            self.polled.add(job_id)
            return response(200, {"status": "running"})
        _, finished_at, attempts, _ = JOBS[job_id]
        return response(200, {"status": "done", "attempts": attempts, "output": "blue",
                              "timings": {"enqueued_at": 100, "finished_at": finished_at}})


def read_rows(path: Path) -> list[dict[str, str]]:
    with path.open() as file:
        return list(csv.DictReader(file))


def run_redis_cli(
    monkeypatch: pytest.MonkeyPatch, cluster: ClusterStub, path: Path,
) -> tuple[int, dict[str, Any], list[dict[str, Any]]]:
    clock = Clock()
    monkeypatch.setattr(chaos, "Experiment", partial(chaos.Experiment, clock=clock.now, sleep=clock.advance))
    monkeypatch.setattr(chaos, "wait_for", partial(chaos.wait_for, clock=clock.now, sleep=clock.advance))
    monkeypatch.setattr(load_test, "collect_jobs",
                        partial(load_test.collect_jobs, clock=clock.now, sleep=clock.advance))
    monkeypatch.setattr(chaos.time, "time_ns", lambda: RESTART_MS * 1_000_000)
    samples = iter([
        {"observed_at_ms": 0, "desired": 0, "ready": 0, "pods": 0},
        {"observed_at_ms": 300, "desired": 2, "ready": 2, "pods": 2},
        {"observed_at_ms": 800, "desired": 2, "ready": 2, "pods": 2},
        {"observed_at_ms": 900, "desired": 0, "ready": 0, "pods": 0},
    ])
    monkeypatch.setattr(chaos, "read_sample", lambda _cluster: next(samples))
    monkeypatch.setattr(chaos, "Cluster", lambda _path: cluster)
    monkeypatch.setattr(chaos, "local_session", lambda: nullcontext(GatewayStub()))
    monkeypatch.setattr(chaos, "new_run", lambda _root: path)
    monkeypatch.setattr(sys, "argv", ["chaos.py", "redis", "--burst", "3"])
    result = chaos.main()
    return (result, json.loads((path / "outcome.json").read_text()),
            json.loads((path / "actions.json").read_text()))


def test_redis_workflow_requires_completions_by_a_surviving_uid(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    cluster = ClusterStub()
    code, outcome, actions = run_redis_cli(monkeypatch, cluster, tmp_path)

    assert code == 0 and outcome["passed"]
    assert outcome["finished_on_surviving_workers"] == 1
    assert outcome["duplicates"] == 5 and outcome["retried_jobs"] == 1
    assert actions == [
        {"action": "redis_deleted", "at_ms": 500, "open_jobs": 3, "uid": "old", "replacement_uid": "new"},
        {"action": "redis_ready", "at_ms": 500, "surviving_workers": ["survivor"]},
    ]
    assert [(keys, args) for _, keys, args in cluster.eval_calls] == [
        (("job:before", "job:boundary", "job:replaced"), ()),
        (("job:before", "job:boundary", "job:replaced"), ("500", "survivor")),
    ]
    assert [row["desired"] for row in read_rows(tmp_path / "timeline.csv")] == ["0", "2", "2", "0"]
    assert json.loads((tmp_path / "events.json").read_text()) == {"items": [{"reason": "Started"}]}


@pytest.mark.parametrize("fail_restart", [False, True])
def test_redis_workflow_preserves_accepted_rows_and_restores_simulator(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, fail_restart: bool,
) -> None:
    cluster = ClusterStub()
    cluster.fail_restart = fail_restart
    code, outcome, actions = run_redis_cli(monkeypatch, cluster, tmp_path)

    assert code == int(fail_restart) and outcome["passed"] is not fail_restart
    assert outcome["done"] == 3 and outcome["lost"] == 0
    assert [row["job_id"] for row in read_rows(tmp_path / "accepted.csv")] == list(JOBS)
    assert {(row["job_id"], row["status"]) for row in read_rows(tmp_path / "jobs.csv")} == {
        (job_id, "done") for job_id in JOBS
    }
    patches = [json.loads(call[-1]) for call in cluster.calls if call[0] == "patch"]
    assert [patch["spec"]["template"]["spec"]["initContainers"][0]["args"] for patch in patches] == [
        ["--mode", "random", "--time-to-first-token", "1200ms"], ORIGINAL_ARGS,
    ]
    if fail_restart:
        assert [action["action"] for action in actions] == ["fault_error"]
        assert outcome["finished_on_surviving_workers"] == 0


@pytest.mark.parametrize("annotation", [chaos.PAUSE, "autoscaling.keda.sh/paused"])
def test_existing_pause_is_rejected_without_changing_cluster(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, annotation: str,
) -> None:
    cluster = ClusterStub()
    cluster.annotations[annotation] = "0"
    monkeypatch.setattr(chaos, "read_sample",
                        lambda _cluster: {"observed_at_ms": 0, "desired": 0, "ready": 0, "pods": 0})
    args = Namespace(scenario="redis", seed=0)
    with requests.Session() as session, pytest.raises(RuntimeError, match="Clear the ScaledObject pause"):
        chaos.run_experiment(args, cast(Cluster, cluster), session, tmp_path)
    assert cluster.calls == []
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("flag,value", [
    ("--burst", "0"), ("--max-tokens", "0"), ("--timeout", "nan"), ("--timeout", "-1"),
])
def test_invalid_chaos_cli_fails_before_creating_run(
    monkeypatch: pytest.MonkeyPatch, flag: str, value: str,
) -> None:
    monkeypatch.setattr(sys, "argv", ["chaos.py", "redis", flag, value])

    def unexpected_run(_root: Path) -> Path:
        pytest.fail("invalid arguments created a run")

    monkeypatch.setattr(chaos, "new_run", unexpected_run)
    with pytest.raises(SystemExit) as error:
        chaos.main()
    assert error.value.code == 2


def test_empty_duplicate_query_has_no_keys() -> None:
    cluster = ClusterStub()
    assert chaos.duplicate_count(cast(Cluster, cluster), []) == 0
    assert [(keys, args) for _, keys, args in cluster.eval_calls] == [((), ())]


def test_scaledown_holds_zero_and_restores_with_injected_time(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cluster = ClusterStub()
    clock = Clock()
    samples = iter([
        {"observed_at_ms": 0, "desired": 0, "ready": 0, "pods": 1},
        {"observed_at_ms": 500, "desired": 0, "ready": 0, "pods": 0},
    ])
    monkeypatch.setattr(chaos, "read_sample", lambda _cluster: next(samples))

    experiment = chaos.Experiment(cast(Cluster, cluster), "scaledown", 0, clock.now, clock.advance)
    experiment.scale_down(3)

    assert clock.now() == 30.5
    assert [action["action"] for action in experiment.actions] == [
        "zero_requested", "zero_reached", "scaling_restored",
    ]
    assert [call[2] for call in cluster.calls] == [f"{chaos.PAUSE}=0", f"{chaos.PAUSE}-"]


GKE_CONTEXT = "gke_trial-project_us-central1-a_s2z-gke"
WORKER_VM = "gke-s2z-gke-workers-abcd-1234"


class GkeStub(ClusterStub):
    context = GKE_CONTEXT

    def run(self, *args: str, timeout: float = 15) -> str:
        if args[-1] == f"{chaos.PAUSE}=0":
            self.annotations = {chaos.PAUSE: "0"}
        if args[-1] == f"{chaos.PAUSE}-":
            self.annotations = {}
        return super().run(*args)

    def workers(self) -> list[dict[str, Any]]:
        worker = pod("worker", "worker-uid")
        return [{**worker, "spec": {"nodeName": WORKER_VM}}]

    def data(self, *args: str) -> dict[str, Any]:
        if args == ("get", "node", WORKER_VM):
            return {"metadata": {"name": WORKER_VM, "labels": {
                "pool": "workers", "cloud.google.com/gke-nodepool": "workers",
            }}, "spec": {"providerID": f"gce://trial-project/us-central1-a/{WORKER_VM}"}}
        return super().data(*args)


@pytest.mark.parametrize("confirm", [False, True])
def test_gke_node_delete_prints_exact_confirmed_command(
    capsys: pytest.CaptureFixture[str], confirm: bool,
) -> None:
    cluster = GkeStub()
    ran: list[list[str]] = []
    experiment = chaos.GkeExperiment(cluster, "node-delete", 42, confirm=confirm,
                                     execute=lambda command: ran.append(list(command)))
    experiment.observe([{"job_id": "one", "status": "running"}])
    experiment.observe([{"job_id": "one", "status": "running"}])

    argv = ["gcloud", "compute", "instances", "delete", WORKER_VM,
            "--project=trial-project", "--zone=us-central1-a", "--quiet"]
    assert capsys.readouterr().out.strip() == " ".join(argv)
    assert ran == ([argv] if confirm else [])
    assert [action["action"] for action in experiment.actions] == [
        "node_deleted" if confirm else "node_delete_preview",
    ]


@pytest.mark.parametrize("invalid", ["pool", "cloud.google.com/gke-nodepool", "providerID"])
def test_gke_node_delete_rejects_foreign_worker_node(invalid: str) -> None:
    class WrongNode(GkeStub):
        def data(self, *args: str) -> dict[str, Any]:
            node = super().data(*args)
            if invalid == "providerID":
                return {**node, "spec": {"providerID": f"gce://foreign/us-central1-a/{WORKER_VM}"}}
            return {**node, "metadata": {**node["metadata"], "labels": {
                **node["metadata"]["labels"], invalid: "system",
            }}}

    experiment = chaos.GkeExperiment(WrongNode(), "node-delete", 42, confirm=True,
                                     execute=lambda command: pytest.fail("unsafe deletion"))
    with pytest.raises(RuntimeError, match="worker node"):
        experiment.observe([{"job_id": "one", "status": "running"}])


def test_gke_kill_cadence_and_terminal_stop() -> None:
    clock = Clock()
    cluster = GkeStub()
    experiment = chaos.GkeExperiment(cluster, "kill", 42, clock=clock.now, sleep=clock.advance)
    steps = [(0, "running", 1), (19.5, "running", 1), (20, "running", 2), (40, "done", 2)]
    for seconds, status, kills in steps:
        clock.seconds = seconds
        experiment.observe([{"job_id": "one", "status": status}])
        assert len(cluster.calls) == kills
    assert cluster.calls == [
        ("delete", "pod", "worker", "--grace-period=0", "--force", "--wait=false"),
    ] * 2


@pytest.mark.parametrize("interrupt", [False, True])
def test_gke_pause_is_removed_after_30_seconds_or_failure(interrupt: bool) -> None:
    clock = Clock()
    cluster = GkeStub()

    def sleep(seconds: float) -> None:
        clock.advance(seconds)
        if interrupt:
            raise RuntimeError("hold interrupted")

    experiment = chaos.GkeExperiment(cluster, "scaledown", 42, clock=clock.now, sleep=sleep)
    if interrupt:
        with pytest.raises(RuntimeError, match="interrupted"):
            experiment.scale_down(3)
    else:
        experiment.scale_down(3)
    assert clock.now() == 30
    assert cluster.calls == [
        ("annotate", "scaledobject/worker", f"{chaos.PAUSE}=0"),
        ("wait", "deployment/worker", "--for=jsonpath={.spec.replicas}=0", "--timeout=30s"),
        ("annotate", "scaledobject/worker", f"{chaos.PAUSE}-"),
    ]


def test_gke_pause_reconciles_an_uncertain_write_and_retries_cleanup() -> None:
    class TimedOutCluster(GkeStub):
        def run(self, *args: str, timeout: float = 15) -> str:
            if args[-1] == f"{chaos.PAUSE}=0":
                super().run(*args)
                raise TimeoutError("annotate response timed out")
            if len(self.calls) == 1:
                self.calls.append(args)
                raise TimeoutError("cleanup response timed out")
            return super().run(*args)

    cluster = TimedOutCluster()
    clock = Clock()
    experiment = chaos.GkeExperiment(cluster, "scaledown", 42, clock=clock.now, sleep=clock.advance)
    with pytest.raises(TimeoutError, match="annotate response timed out"):
        experiment.scale_down(1)
    assert not cluster.annotations
    assert [call[-1] for call in cluster.calls] == [f"{chaos.PAUSE}=0", f"{chaos.PAUSE}-", f"{chaos.PAUSE}-"]


def test_gke_pause_times_out_when_keda_does_not_request_zero() -> None:
    clock = Clock()

    class NonzeroCluster(GkeStub):
        def run(self, *args: str, timeout: float = 15) -> str:
            if args[0] == "wait":
                clock.advance(timeout)
                raise subprocess.TimeoutExpired(list(args), timeout)
            return super().run(*args)

    cluster = NonzeroCluster()
    experiment = chaos.GkeExperiment(cluster, "scaledown", 42, clock=clock.now, sleep=clock.advance)
    with pytest.raises(TimeoutError, match="KEDA did not request zero"):
        experiment.scale_down(1)
    assert clock.now() == 30
    assert cluster.calls[-1][-1] == f"{chaos.PAUSE}-"


def test_gke_scale_down_leaves_an_existing_pause_alone() -> None:
    cluster = GkeStub()
    cluster.annotations = {chaos.PAUSE: "2"}
    experiment = chaos.GkeExperiment(cluster, "scaledown", 42)
    with pytest.raises(RuntimeError, match="Clear the ScaledObject pause"):
        experiment.scale_down(1)
    assert not cluster.calls


class RedisStub:
    def __init__(self) -> None:
        self.reads = 0
        self.keys: list[str] = []
        self.completed = False

    def pipeline(self, *, transaction: bool) -> Any:
        assert not transaction
        self.keys = []
        return self

    def __enter__(self) -> Any:
        return self

    def __exit__(self, *args: Any) -> None:
        return None

    def hmget(self, key: str, fields: tuple[str, ...]) -> None:
        assert fields == ("status", "attempts", "created_at", "enqueued_at", "claimed_at",
                          "first_token_at", "finished_at", "duplicate_completions")
        self.keys.append(key)

    def execute(self) -> list[list[str | None]]:
        self.reads += 1
        if self.reads == 1:
            raise redis.ConnectionError("temporary outage")
        data = {
            "job:one": ["done", "2", "100", "101", "110", "113", "116", "2"],
            "job:two": ["failed", "1", "100", "101", "111", None, "117", None],
            "job:three": ["dead", "3", "100", "101", "110", None, "120", None],
            "job:lost": [None] * 8,
            "job:busy": ["done" if self.completed else "running", "1", "100", "101", "110",
                         None, None, "3"],
        }
        return [data[key] for key in self.keys]


def test_gke_redis_distinguishes_loss_from_timeout_and_outage() -> None:
    client = RedisStub()
    clock = Clock()
    ids = ["one", "two", "three", "lost", "busy"]
    assert chaos.redis_snapshot(client, []) == ([], 0)
    rows = chaos.collect_redis_jobs(client, ids, 2, lambda rows: None, clock.now, clock.advance)

    assert client.reads == 2
    assert [row["status"] for row in rows] == ["done", "failed", "dead", "lost", "running"]
    assert rows[0]["attempts"] == 2 and rows[0]["first_token_at"] == 113
    assert chaos.summarize(rows) == {"jobs": 5, "done": 1, "failed": 1, "dead": 1,
                                     "lost": 1, "unresolved": 1}
    assert chaos.redis_snapshot(client, ids)[1] == 5


@pytest.mark.parametrize("redis_error", [False, True])
def test_gke_cli_drains_before_final_redis_count_or_keeps_uncertain_jobs(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str],
    redis_error: bool,
) -> None:
    clock = Clock()

    class RunRedis(RedisStub):
        def execute(self) -> list[list[str | None]]:
            self.reads += 1
            assert self.keys == ["job:one"]
            if redis_error:
                raise redis.ResponseError("malformed job hash")
            status = "running" if self.reads == 1 else "done"
            duplicates = "2" if self.completed else None
            return [[status, "1", "100", "101", "110", "113", "116", duplicates]]

    client = RunRedis()
    cluster = GkeStub()
    session = requests.Session()

    def post(url: str, **kwargs: Any) -> requests.Response:
        assert url == "http://127.0.0.1:28080/v1/jobs"
        return response(202, {"job_id": "one"})

    def open_redis(**kwargs: Any) -> RunRedis:
        assert (kwargs["host"], kwargs["port"], kwargs["db"], kwargs["decode_responses"]) == (
            "127.0.0.1", 26379, 0, True,
        )
        return client

    def drain(condition: Any, description: str, timeout: float, *, interval: int) -> None:
        assert client.reads == 2
        assert timeout == 900 and interval == 5
        client.completed = True

    monkeypatch.setattr(chaos, "GkeCluster", lambda *args: cluster)
    monkeypatch.setattr(chaos.subprocess, "run", lambda *args, **kwargs: pytest.fail("real subprocess"))
    monkeypatch.setattr(chaos.redis, "Redis", open_redis)
    monkeypatch.setattr(chaos, "wait_for", drain)
    monkeypatch.setattr(chaos, "collect_redis_jobs",
                        partial(chaos.collect_redis_jobs, clock=clock.now, sleep=clock.advance))
    monkeypatch.setattr(session, "post", post)
    monkeypatch.setattr(session, "get", lambda *args, **kwargs: pytest.fail("used gateway for polling"))
    monkeypatch.setattr(chaos, "local_session", lambda: nullcontext(session))
    monkeypatch.setattr(chaos, "new_run", lambda root: tmp_path)
    monkeypatch.setattr(sys, "argv", ["chaos.py", "node-delete", "--environment", "gke", "--burst", "1",
                                     "--context", GKE_CONTEXT, "--kubeconfig", "fixture-kubeconfig"])

    assert chaos.main() == int(redis_error)
    if redis_error:
        outcome = json.loads((tmp_path / "outcome.json").read_text())
        assert outcome["unresolved"] == 1 and outcome["duplicates"] is None and not outcome["passed"]
        assert "malformed job hash" in outcome["errors"][0]
        assert [row["status"] for row in read_rows(tmp_path / "jobs.csv")] == ["unresolved"]
        return
    assert client.reads == 3 and not cluster.calls
    assert "gcloud compute instances delete" in capsys.readouterr().out
    assert json.loads((tmp_path / "outcome.json").read_text()) == {
        "jobs": 1, "done": 1, "failed": 0, "dead": 0, "lost": 0, "unresolved": 0,
        "duplicates": 2, "errors": [], "dry_run": True, "passed": True,
    }
    assert [(row["job_id"], row["status"]) for row in read_rows(tmp_path / "jobs.csv")] == [("one", "done")]


@pytest.mark.parametrize("scenario,environment", [("kill", "gke"), ("node-delete", "kind")])
def test_gke_confirm_flag_is_rejected_outside_node_delete(
    monkeypatch: pytest.MonkeyPatch, scenario: str, environment: str,
) -> None:
    monkeypatch.setattr(sys, "argv", ["chaos.py", scenario, "--environment", environment,
                                     "--confirm-node-delete"])
    monkeypatch.setattr(chaos, "new_run", lambda root: pytest.fail("invalid flags created a run"))
    with pytest.raises(SystemExit) as error:
        chaos.main()
    assert error.value.code == 2
