"""Replay profiler inputs through the CLI without a cluster, Redis, or HTTP socket."""

import csv
import json
import sys
from pathlib import Path
from typing import Any

import pytest
import requests

import load_test
import measure_cold_start as profiler

GATEWAY = "http://gateway.invalid"
ACTIVATION_UID = "activation-before"
POD_UID = "fixture-pod-uid"
JOB_ID = "fixture-job"
POD = {
    "metadata": {
        "name": "worker-fixture",
        "uid": POD_UID,
        "creationTimestamp": "1970-01-01T00:00:05Z",
    },
    "spec": {"nodeName": "fixture-worker-node"},
    "status": {
        "initContainerStatuses": [{
            "name": "backend", "imageID": "sha256:runtime-backend",
            "state": {"running": {"startedAt": "1970-01-01T00:00:06.200Z"}},
        }],
        "containerStatuses": [{"name": "worker", "imageID": "sha256:runtime-worker"}],
    },
}
NODE = {"status": {"conditions": [{
    "type": "Ready", "status": "True", "lastTransitionTime": "1970-01-01T00:00:05.500Z",
}]}}


def event(uid: str, reason: str, stamp: str, involved: dict[str, str], message: str = "") -> dict:
    return {"metadata": {"uid": uid, "resourceVersion": "1"}, "reason": reason,
            "eventTime": f"1970-01-01T00:00:{stamp}Z", "involvedObject": involved, "message": message}


STALE = event(ACTIVATION_UID, "KEDAScaleTargetActivated", "04.500", {"name": "worker"})
EVENTS = [
    STALE,
    event("activation-after", "KEDAScaleTargetActivated", "04.700", {"name": "worker"}),
    event("autoscaler", "TriggeredScaleUp", "05.120", {"uid": POD_UID}),
    event("old-pull", "Pulled", "05.750", {"uid": POD_UID, "fieldPath": "backend"}, "Pulled in 3s"),
    event("new-pull", "Pulled", "06.000", {"uid": POD_UID, "fieldPath": "backend"}, "Pulled in 1.25s"),
    event("cached-pull", "Pulled", "06.000", {"uid": POD_UID, "fieldPath": "worker"},
          "Image already present on machine"),
    event("other-pod", "Pulled", "06.040", {"uid": "other"}, "Pulled in 9s"),
]


class Replay:
    def __init__(self) -> None:
        self.accepted = False

    def settings(self) -> dict:
        return {"env": "local-kind", "image_digest": {"gateway": "sha256:gateway"}}

    def deployment(self) -> dict:
        return {"spec": {"replicas": int(self.accepted)}, "status": {"readyReplicas": int(self.accepted)}}

    def workers(self) -> list[dict]:
        return [POD] if self.accepted else []

    def events(self) -> dict:
        return {"items": EVENTS if self.accepted else [STALE]}

    def redis(self, *command: str) -> str:
        return {
            ("HGET", f"job:{JOB_ID}", "worker"): "worker-fixture",
            ("HGET", f"job:{JOB_ID}", "enqueued_at"): "4100",
            ("HGET", f"job:{JOB_ID}", "first_token_at"): "8000",
            ("HGET", f"job:{JOB_ID}", "finished_at"): "8300",
            ("HSTRLEN", f"job:{JOB_ID}", "output"): "5",
            ("HGET", "worker:worker-fixture", "started_at"): "6250",
            ("HGET", "worker:worker-fixture", "backend_ready_at"): "6600",
        }[command]

    def kubectl(self, argv: list[str], *, text: bool, timeout: float) -> str:
        assert argv[:7] == [
            "kubectl", "--kubeconfig", "fixture-kubeconfig", "--context", "explicit-context",
            "--namespace", "explicit-namespace",
        ]
        assert text and timeout == 15
        command = argv[7:]
        if command[:5] == ["exec", "fixture-redis", "--", "redis-cli", "--raw"]:
            return self.redis(*command[5:]) + "\n"
        assert command[-2:] == ["-o", "json"]
        query = tuple(command[:-2])
        if query == ("get", "deployment", "worker"):
            deployment = self.deployment()
            deployment["spec"]["template"] = {"spec": {
                "containers": [{"name": "worker", "image": "fixture-worker:v1", "env": [
                    {"name": "MODEL", "value": "fixture-model"},
                    {"name": "BACKEND_KIND", "value": "ollama"},
                ]}],
                "initContainers": [{"name": "backend", "image": "fixture-backend:v1"}],
            }}
            result = deployment
        else:
            result = {
                ("get", "scaledobject", "worker"): {"spec": {"minReplicaCount": 0}},
                ("get", "nodes", "-l", "pool=workers"): {"items": []},
                ("get", "node", "fixture-worker-node"): NODE,
                ("get", "pods", "-l", "app=worker"): {"items": self.workers()},
                ("get", "events"): self.events(),
            }[query]
        return json.dumps(result)


def response(code: int, body: dict[str, Any] | None = None) -> requests.Response:
    reply = requests.Response()
    reply.status_code = code
    reply._content = json.dumps(body or {}).encode()
    return reply


def forbid(*args: object, **kwargs: object) -> None:
    pytest.fail("Unexpected wait or process call")


def install_replay(
    monkeypatch: pytest.MonkeyPatch, replay: Replay, *, submit: int = 202,
    terminal: int = 200, health: int = 200,
) -> requests.Session:
    session = requests.Session()

    def post(url: str, *, json: dict, headers: dict, timeout: float) -> requests.Response:
        assert url == f"{GATEWAY}/v1/jobs"
        assert json["max_tokens"] == 4
        assert headers["Idempotency-Key"] == "fixture-run-0" and timeout > 0
        replay.accepted = submit == 202
        return response(submit, {"job_id": JOB_ID})

    def get(url: str, *, timeout: float) -> requests.Response:
        assert timeout > 0
        if url == f"{GATEWAY}/healthz":
            return response(health)
        assert replay.accepted and url == f"{GATEWAY}/v1/jobs/{JOB_ID}"
        return response(terminal, {"status": "done", "output": "azure", "attempts": 1, "timings": {
            "enqueued_at": 4100, "first_token_at": 8000, "finished_at": 8300,
        }})

    real_observation = profiler.Observation
    real_wait_idle = profiler.wait_idle
    real_collect = load_test.collect_jobs
    ticks = iter([4_050_000_000, 8_350_000_000])

    monkeypatch.setattr(session, "post", post)
    monkeypatch.setattr(session, "get", get)
    monkeypatch.setattr(profiler, "local_session", lambda: session)
    monkeypatch.setattr(profiler, "Observation", lambda cluster: real_observation(cluster, lambda: next(ticks)))
    monkeypatch.setattr(profiler, "wait_idle", lambda *args: real_wait_idle(*args, clock=lambda: 0, sleep=forbid))
    monkeypatch.setattr(load_test, "collect_jobs",
                        lambda *args, **kwargs: real_collect(*args, **kwargs, clock=lambda: 0, sleep=forbid))
    return session


def artifact(run: Path, name: str) -> dict:
    return json.loads((run / name).read_text())


def table(run: Path, name: str) -> list[dict[str, str]]:
    with (run / name).open(newline="") as source:
        return list(csv.DictReader(source))


@pytest.mark.parametrize("environment, provisioning", [("kind", None), ("gke", 500)])
def test_profile_cli_preserves_correlated_evidence(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str],
    environment: str, provisioning: int | None,
) -> None:
    replay = Replay()
    install_replay(monkeypatch, replay)
    run = tmp_path / "fixture-run"

    def make_run(root: Path) -> Path:
        assert root == tmp_path
        run.mkdir()
        return run

    monkeypatch.setattr(profiler, "new_run", make_run)
    monkeypatch.setattr(profiler, "git_sha", lambda: "fixture-commit")
    argv = ["measure_cold_start", "--environment", environment, "--results", str(tmp_path),
            "--gateway", GATEWAY, "--seed", "17", "--max-tokens", "4"]
    if environment == "gke":
        argv += ["--kubeconfig", "fixture-kubeconfig", "--context", "explicit-context",
                 "--namespace", "explicit-namespace", "--redis-pod", "fixture-redis"]
        monkeypatch.setattr(profiler.subprocess, "check_output", replay.kubectl)
    else:
        monkeypatch.setattr(profiler, "Cluster", lambda kubeconfig: replay)
        monkeypatch.setattr(profiler.subprocess, "check_output", forbid)
    monkeypatch.setattr(sys, "argv", argv)

    assert profiler.main() == 0
    assert table(run, "accepted.csv") == [{"job_id": JOB_ID}]
    assert [job["status"] for job in table(run, "jobs.csv")] == ["done"]
    assert [sample["desired"] for sample in table(run, "timeline.csv")] == ["0", "1"]
    assert artifact(run, "events.json") == {"items": EVENTS}
    assert artifact(run, "outcome.json") == {
        "passed": True, "job_id": JOB_ID, "job_status": "done", "image_pull_ms": 1250,
        "cold_to_first_token_ms": 3900, "model_load_ms": 400, "node_provisioning_ms": provisioning,
    }
    phases = {row["phase"]: row for row in table(run, "phases.csv")}
    assert phases["T1"]["timestamp_ms"] == "4700"
    assert phases["T1"]["source"] == "Kubernetes KEDAScaleTargetActivated event"
    assert phases["T3"]["timestamp_ms"] == ("5120" if provisioning is not None else "")
    assert phases["T4"]["timestamp_ms"] == ("5500" if provisioning is not None else "")
    settings = artifact(run, "settings.json")
    assert settings["image_digest"]["worker"] == "sha256:runtime-worker"
    assert settings["image_digest"]["backend"] == "sha256:runtime-backend"
    assert (settings["seed"], settings["max_tokens"]) == (17, 4)
    if environment == "gke":
        assert settings["context"] == "explicit-context" and settings["namespace"] == "explicit-namespace"
        assert settings["model"] == "fixture-model" and settings["backend"] == "ollama"
        assert artifact(run, "node.json") == NODE
    else:
        assert not (run / "node.json").exists()
    assert "First token" in capsys.readouterr().out


@pytest.mark.parametrize("submit, terminal, status", [(503, 200, None), (202, 404, "lost")])
def test_incomplete_profile_keeps_failure_evidence(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, submit: int, terminal: int, status: str | None,
) -> None:
    replay = Replay()
    session = install_replay(monkeypatch, replay, submit=submit, terminal=terminal)
    args = profiler.argparse.Namespace(environment="kind", gateway=GATEWAY, idle_timeout=1,
                                       max_tokens=4, seed=17, timeout=1)
    run = tmp_path / "fixture-run"
    run.mkdir()
    assert not profiler.run_profile(replay, run, args, session)
    assert artifact(run, "outcome.json") == {
        "passed": False, "job_id": JOB_ID if status else None, "job_status": status,
    }
    assert table(run, "phases.csv") == []
    assert artifact(run, "settings.json")["seed"] == 17
    assert (run / "submission_error.json").is_file() == (status is None)
    assert not (run / "redis-timestamps.json").exists()


@pytest.mark.parametrize("argv", [
    ["--max-tokens", "0"], ["--timeout", "nan"], ["--idle-timeout", "inf"],
    ["--environment", "gke", "--context", "explicit-context"],
])
def test_profiler_rejects_invalid_args_before_a_run(monkeypatch: pytest.MonkeyPatch, argv: list[str]) -> None:
    monkeypatch.setattr(sys, "argv", ["measure_cold_start", *argv])
    monkeypatch.setattr(profiler, "new_run", forbid)
    with pytest.raises(SystemExit) as caught:
        profiler.main()
    assert caught.value.code == 2


def test_idle_wait_stops_at_the_deadline() -> None:
    now = 0.0
    delays: list[float] = []
    replay = Replay()
    replay.accepted = True
    observer = profiler.Observation(replay, lambda: 0)

    def advance(delay: float) -> None:
        nonlocal now
        now += delay
        delays.append(delay)

    with pytest.raises(TimeoutError, match="did not reach zero"):
        profiler.wait_idle(observer, None, 1, clock=lambda: now, sleep=advance)
    assert delays == [0.5, 0.5]
