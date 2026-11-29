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
