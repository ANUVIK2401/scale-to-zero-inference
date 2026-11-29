"""Check kind isolation and smoke-run evidence with scripted local responses."""

import csv
import json
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path
from threading import Event
from typing import Any

import pytest
import requests

import kube_local
import smoke


def test_kind_commands_pin_kubeconfig_context_and_namespace(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    config = tmp_path / "kind config"
    commands: list[tuple[list[str], bool, float]] = []

    def check_output(args: list[str], *, text: bool, timeout: float) -> str:
        commands.append((args, text, timeout))
        return '{"items":[]}' if "-o" in args else "0\n"

    monkeypatch.setenv("KUBECONFIG", "/unused/environment-config")
    monkeypatch.setattr(subprocess, "check_output", check_output)
    cluster = kube_local.Cluster(config)
    assert cluster.workers() == []
    assert cluster.events() == {"items": []}
    assert cluster.redis("XLEN", "jobs") == "0"

    prefix = ["kubectl", "--kubeconfig", str(config), "--context", "kind-s2z-local",
              "--namespace", "s2z"]
    assert commands == [
        (prefix + ["get", "pods", "-l", "app=worker", "-o", "json"], True, 15),
        (prefix + ["get", "events", "-o", "json"], True, 15),
        (prefix + ["exec", "redis-0", "--", "redis-cli", "--raw", "XLEN", "jobs"], True, 15),
    ]


def test_settings_identify_live_images_and_keda(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cluster = kube_local.Cluster()
    args = ["--model", "fixture-model"]
    api = {
        ("get", "deployment", "worker"): {
            "spec": {"template": {"spec": {
                "containers": [{"name": "worker", "image": "s2z-worker:local",
                                "env": [{"name": "MODEL", "value": "fixture-model"}]}],
                "initContainers": [{"name": "backend", "image": "ghcr.io/fixture/sim:v1",
                                    "args": args}],
            }}},
        },
        ("get", "pods", "-l", "app in (gateway,redis)"): {
            "items": [
                {"status": {"containerStatuses": [{"name": "redis", "imageID": "redis-digest"}]}},
                {"status": {"containerStatuses": [{"name": "gateway", "imageID": "gateway-digest"}]}},
                {"status": {}},
            ],
        },
        ("get", "deployment", "keda-operator", "-n", "keda"): {
            "metadata": {"labels": {"helm.sh/chart": "keda-fixture"}},
            "spec": {"template": {"spec": {"containers": [{"image": "keda-fixture-image"}]}}},
        },
        ("get", "scaledobject", "worker"): {
            "spec": {"pollingInterval": 5, "cooldownPeriod": 10, "minReplicaCount": 0},
        },
    }
    monkeypatch.setattr(cluster, "data", lambda *request: api[request])
    monkeypatch.setattr(kube_local, "git_sha", lambda: "fixture-sha")
    digests = {"docker.io/library/s2z-worker:local": "worker-digest",
               "ghcr.io/fixture/sim:v1": "backend-digest"}

    def check_output(command: list[str], *, text: bool, timeout: float) -> str:
        assert command[:-1] == ["docker", "exec", "s2z-local-control-plane",
                                "crictl", "inspecti", "-o", "json"]
        assert text and timeout == 15
        return json.dumps({"status": {"id": digests[command[-1]]}})

    monkeypatch.setattr(subprocess, "check_output", check_output)
    assert cluster.settings() == {
        "git_sha": "fixture-sha",
        "env": "local-kind",
        "context": "kind-s2z-local",
        "namespace": "s2z",
        "backend": "llm-d-inference-sim",
        "backend_image": "ghcr.io/fixture/sim:v1",
        "backend_args": args,
        "model": "fixture-model",
        "image_digest": {"gateway": "gateway-digest", "redis": "redis-digest",
                         "worker": "worker-digest", "backend": "backend-digest"},
        "keda": {"chart": "keda-fixture", "image": "keda-fixture-image",
                 "pollingInterval": 5, "cooldownPeriod": 10, "minReplicaCount": 0},
    }


class ScriptedCluster:
    def __init__(self, scales: Sequence[tuple[int, int | None, int]]) -> None:
        self.scales = iter(scales)
        self.pod_count = 0

    def deployment(self) -> dict[str, Any]:
        replicas, ready, self.pod_count = next(self.scales)
        status = {"readyReplicas": ready} if ready is not None else {}
        return {"spec": {"replicas": replicas}, "status": status}

    def workers(self) -> list[dict[str, str]]:
        return [{"name": f"worker-{i}"} for i in range(self.pod_count)]

    def settings(self) -> dict[str, Any]:
        return {"keda": {"pollingInterval": 5, "cooldownPeriod": 10}, "model": "fixture-model"}

    def events(self) -> dict[str, Any]:
        return {"items": [{"reason": "ScaledObjectReady"}]}


class ScriptedStop:
    def __init__(self, samples: int) -> None:
        self.checks = iter([False] * samples + [True])
        self.stopped = False

    def wait(self, seconds: float) -> bool:
        assert seconds == smoke.SAMPLE_INTERVAL
        return next(self.checks)

    def set(self) -> None:
        self.stopped = True


class InlineExecutor:
    def __init__(self, *, max_workers: int) -> None:
        assert max_workers == 1

    def __enter__(self) -> "InlineExecutor":
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def submit(self, function: Any, *args: Any) -> Any:
        from concurrent.futures import Future

        future = Future()
        future.set_result(function(*args))
        return future


def response(status: int, data: object) -> requests.Response:
    reply = requests.Response()
    reply.status_code = status
    reply._content = json.dumps(data).encode()
    return reply


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="") as rows:
        return list(csv.DictReader(rows))


def set_cli(monkeypatch: pytest.MonkeyPatch, root: Path, *args: str) -> None:
    monkeypatch.setattr(sys, "argv", ["smoke.py", "--results", str(root), *args])

    def new_run(results: Path) -> Path:
        run = results / "fixture-run"
        run.mkdir()
        return run

    monkeypatch.setattr(smoke, "new_run", new_run)


def fake_gateway(monkeypatch: pytest.MonkeyPatch, ids: Sequence[str], missing: set[str]) -> None:
    accepted = iter(ids)

    def post(_self: requests.Session, url: str, **kwargs: Any) -> requests.Response:
        assert url == "http://127.0.0.1:18080/v1/jobs"
        assert kwargs["json"]["max_tokens"] == 8
        return response(202, {"job_id": next(accepted)})

    def get(_self: requests.Session, url: str, **_kwargs: Any) -> requests.Response:
        if url == "http://127.0.0.1:18080/healthz":
            return response(200, "ok")
        assert url.startswith("http://127.0.0.1:18080/v1/jobs/")
        job = url.rsplit("/", 1)[1]
        if job in missing:
            return response(404, {})
        return response(200, {"status": "done", "output": "fixture", "attempts": 1,
                              "timings": {"enqueued_at": 1000, "finished_at": 6500}})

    monkeypatch.setattr(requests.Session, "post", post)
    monkeypatch.setattr(requests.Session, "get", get)


@pytest.mark.parametrize(
    ("ids", "missing", "expected_ids", "statuses", "code"),
    [
        (("job-a", "job-b"), set(), ["job-a", "job-b"], ["done", "done"], 0),
        (("job-a", "job-b"), {"job-b"}, ["job-a", "job-b"], ["done", "lost"], 1),
        (("job-a", "job-a"), set(), ["job-a"], ["done"], 1),
    ],
    ids=["exact-poll-boundary", "accepted-job-missing", "duplicate-accepted-id"],
)
def test_smoke_cli_records_jobs_and_replica_transitions(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, ids: tuple[str, ...], missing: set[str],
    expected_ids: list[str], statuses: list[str], code: int,
) -> None:
    cluster = ScriptedCluster([(0, None, 0), (1, 1, 1), (0, None, 0)])
    monkeypatch.setattr(smoke, "Cluster", lambda _path: cluster)
    monkeypatch.setattr(smoke, "ThreadPoolExecutor", InlineExecutor)
    ticks = iter([900, 6000, 8000])
    read_sample = smoke.read_sample
    monkeypatch.setattr(smoke, "read_sample",
                        lambda client: read_sample(client, lambda: next(ticks) * 1_000_000))
    stop = ScriptedStop(samples=2)
    events = iter([stop, Event()])
    monkeypatch.setattr(smoke, "Event", lambda: next(events))
    fake_gateway(monkeypatch, ids, missing)
    set_cli(monkeypatch, tmp_path, "--burst", "2")

    assert smoke.main() == code

    run = tmp_path / "fixture-run"
    outcome = json.loads((run / "outcome.json").read_text())
    assert outcome["passed"] is (code == 0)
    assert outcome["activation_ms"] == 5000
    assert outcome["peak_ready"] == 1
    assert outcome["returned_to_zero"] is True
    assert [row["job_id"] for row in read_csv(run / "accepted.csv")] == expected_ids
    assert [row["status"] for row in read_csv(run / "jobs.csv")] == statuses
    assert read_csv(run / "timeline.csv") == [
        {"observed_at_ms": "900", "desired": "0", "ready": "0", "pods": "0"},
        {"observed_at_ms": "6000", "desired": "1", "ready": "1", "pods": "1"},
        {"observed_at_ms": "8000", "desired": "0", "ready": "0", "pods": "0"},
    ]
    assert json.loads((run / "settings.json").read_text())["burst"] == 2
    assert json.loads((run / "events.json").read_text()) == {"items": [{"reason": "ScaledObjectReady"}]}
    assert (run / "submission_error.json").exists() is (len(expected_ids) < len(ids))
    assert stop.stopped


def test_smoke_cli_retains_evidence_when_worker_is_already_active(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    monkeypatch.setattr(smoke, "Cluster", lambda _path: ScriptedCluster([(1, 1, 1)]))
    fake_gateway(monkeypatch, (), set())
    set_cli(monkeypatch, tmp_path)

    with pytest.raises(RuntimeError, match="requires an idle worker deployment"):
        smoke.main()

    run = tmp_path / "fixture-run"
    assert (run / "events.json").is_file()
    assert (run / "settings.json").is_file()
    assert read_csv(run / "timeline.csv")[0]["ready"] == "1"
    assert not (run / "accepted.csv").exists()


@pytest.mark.parametrize("args", [("--burst", "0"), ("--max-tokens", "0"), ("--timeout", "nan")])
def test_smoke_cli_rejects_invalid_flags_before_creating_run(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, args: tuple[str, str],
) -> None:
    set_cli(monkeypatch, tmp_path, *args)

    with pytest.raises(SystemExit) as error:
        smoke.main()

    assert error.value.code == 2
    assert list(tmp_path.iterdir()) == []
