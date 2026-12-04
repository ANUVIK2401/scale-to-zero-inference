import argparse
import json
import runpy
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

import cloudrun_bench as bench
from cloudrun_bench import deploy_args, latencies, log_ms, log_phases, percentile, phase_row

SYS = "projects/p/logs/run.googleapis.com%2Fvarlog%2Fsystem"
OUT = "projects/p/logs/run.googleapis.com%2Fstdout"
ERR = "projects/p/logs/run.googleapis.com%2Fstderr"
AUDIT = "projects/p/logs/cloudaudit.googleapis.com%2Fsystem_event"


def entry(ts: str, log: str, text: str) -> dict[str, object]:
    return {"timestamp": ts, "logName": log, "textPayload": text}


def test_log_ms_truncates_nanoseconds() -> None:
    assert log_ms({"timestamp": "1970-01-01T00:00:01.123456789Z"}) == 1123
    assert log_ms({"timestamp": "1970-01-01T00:00:02Z"}) == 2000


def test_log_phases_picks_first_of_each_kind() -> None:
    logs = [
        entry("1970-01-01T00:00:00.500Z", AUDIT, ""),
        entry("1970-01-01T00:00:00.700Z", OUT, "old instance shutting down"),
        entry("1970-01-01T00:00:01Z", SYS, "Starting new instance. Reason: AUTOSCALING"),
        entry("1970-01-01T00:00:05Z", OUT, "vLLM API server version 0.10.2"),
        entry("1970-01-01T00:00:09Z", ERR, "INFO:     Application startup complete."),
        entry("1970-01-01T00:00:10Z", SYS, 'STARTUP HTTP probe succeeded after 4 attempts'),
    ]
    assert log_phases(logs) == {"instance_start_ms": 1000, "container_start_ms": 5000,
                                "vllm_ready_ms": 9000, "probe_ok_ms": 10000}
    assert log_phases([]) == dict.fromkeys(("instance_start_ms", "container_start_ms", "vllm_ready_ms",
                                            "probe_ok_ms"))


def test_percentile_nearest_rank() -> None:
    assert percentile([], 50) is None
    assert percentile([5], 95) == 5
    values = list(range(1, 21))
    assert (percentile(values, 50), percentile(values, 95), percentile(values, 100)) == (10, 19, 20)


def test_latencies_only_done_rows() -> None:
    rows = [{"status": "done", "created_at": 100, "finished_at": 350},
            {"status": "failed", "created_at": 100, "finished_at": 900},
            {"status": "done", "created_at": 100, "finished_at": None}]
    assert latencies(rows) == [250]


def test_phase_row_relative_to_enqueue() -> None:
    trial = {"trial": 0, "revision": "r", "status": "done", "instances_before_job": 0, "enqueued_at": 1000,
             "instance_start_ms": 1500, "container_start_ms": None, "vllm_ready_ms": 4000,
             "first_token_at": 4200, "finished_at": 4300}
    row = phase_row(trial)
    assert (row["instance_start"], row["container_start"], row["vllm_ready"], row["first_token"], row["done"]) == \
        (500, None, 3000, 3200, 3300)
    assert row["valid"] is True
    assert phase_row({**trial, "instance_start_ms": 700})["valid"] is True, "within 2 s slack"
    assert phase_row({**trial, "instance_start_ms": -1500})["valid"] is False, "started long before enqueue"
    assert row["start_to_first_token"] == 2700
    assert phase_row({**trial, "instances_before_job": 1})["valid"] is False


@pytest.mark.parametrize("invalid_trial", [{"status": "running"}, {"first_token_at": None}])
def test_phase_row_requires_completion_with_first_token(invalid_trial: dict[str, object]) -> None:
    trial = {"trial": 0, "revision": "r", "status": "done", "instances_before_job": 0,
             "enqueued_at": 1000, "instance_start_ms": 1500, "first_token_at": 4200,
             "finished_at": 4300}
    assert phase_row(trial)["valid"] is True
    assert phase_row({**trial, **invalid_trial})["valid"] is False


def test_deploy_args_baked_uses_prefixed_registry_package() -> None:
    baked = deploy_args("baked", "qwen2.5-1.5b", eager=False)
    assert baked[0] == ("--image=europe-west1-docker.pkg.dev/project-906be6f7-8479-464b-a26/"
                        "s2z-cloudrun/s2z-vllm-qwen2.5-1.5b:v0.10.2")


def test_deploy_args_variants() -> None:
    hf = deploy_args("hf", "qwen2.5-1.5b", eager=False)
    assert "--image=docker.io/vllm/vllm-openai:v0.10.2" in hf
    assert any(a.startswith("--args=--model=Qwen/Qwen2.5-1.5B-Instruct,--dtype=float16") for a in hf)
    assert "--min-instances=0" in hf and "--max-instances=1" in hf and "--no-allow-unauthenticated" in hf
    gcs = deploy_args("gcs", "qwen2.5-7b-awq", eager=True)
    assert any("--model=/weights/Qwen2.5-7B-Instruct-AWQ,--dtype=auto" in a and a.endswith("--enforce-eager")
               for a in gcs)
    assert any(a.startswith("--add-volume=name=weights,type=cloud-storage") for a in gcs)


def test_deploy_args_gcs_uses_instance_local_file_cache() -> None:
    gcs = deploy_args("gcs", "qwen2.5-1.5b", eager=False)
    assert "--add-volume=name=weights-cache,type=in-memory,size-limit=4Gi" in gcs
    assert "--add-volume-mount=volume=weights-cache,mount-path=/mnt/weights-cache" in gcs
    assert any("cache-dir=cr-volume:weights-cache" in arg and
               "file-cache-cache-file-for-range-read=true" in arg for arg in gcs)


@pytest.fixture
def token_file(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> tuple[bench.TokenFile, Mock]:
    shell = Mock(return_value=" fixture-before\n")
    monkeypatch.setattr(bench, "sh", shell)
    # Exercise the refresh loop explicitly without starting a background thread.
    monkeypatch.setattr(bench, "threading", SimpleNamespace(Event=Mock(), Thread=Mock()))
    return bench.TokenFile(tmp_path / "credential-directory"), shell


def test_token_refresh_atomically_replaces_file(token_file: tuple[bench.TokenFile, Mock]) -> None:
    token, shell = token_file
    shell.return_value = "fixture-after\n"
    with token.path.open() as previous:
        token.refresh()
        assert previous.read() == "fixture-before"
    assert token.header() == {"Authorization": "Bearer fixture-after"}


def test_token_refresh_failure_preserves_current_file(
    token_file: tuple[bench.TokenFile, Mock], capsys: pytest.CaptureFixture[str]
) -> None:
    token, shell = token_file
    shell.side_effect = subprocess.CalledProcessError(1, ["gcloud", "auth"])
    token.stop.wait.side_effect = [False, True]

    token.loop()

    assert token.header() == {"Authorization": "Bearer fixture-before"}
    assert "token refresh failed" in capsys.readouterr().out


@pytest.mark.parametrize("lane", [1, 2])
def test_compose_resets_only_active_lane(
    lane: int, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("S2Z_LANE", str(lane))
    driver = runpy.run_path(bench.__file__)
    reset = driver["reset_stack"]
    compose = ["docker", "compose", "-f", str(bench.ROOT / "docker-compose.yml"),
               "-f", str(bench.ROOT / "docker-compose.cloudrun.yml"), "-p", f"s2z-lane{lane}"]
    command = Mock()
    monkeypatch.setitem(reset.__globals__, "subprocess", SimpleNamespace(run=command))
    monkeypatch.setitem(reset.__globals__, "os", SimpleNamespace(environ={"COMPOSE_DISABLE_ENV_FILE": "0"}))
    url = "https://backend.example.invalid"

    reset(url, tmp_path, "qwen2.5-1.5b")

    down, up = command.call_args_list
    assert down.args[0] == [*compose, "down", "-v"]
    assert up.args[0] == [*compose, "up", "-d", "--force-recreate", "--no-build", "redis", "gateway", "worker"]
    for item in (down, up):
        env = item.kwargs["env"]
        assert env["COMPOSE_DISABLE_ENV_FILE"] == "1"
        assert env["BACKEND_URL"] == url
        assert env["TOKEN_DIR"] == str(tmp_path)
        assert env["GATEWAY_PORT"] == str(8080 + lane)
        assert env["WORKER_METRICS_PORT"] == str(9090 + lane)


@pytest.fixture
def experiment_run(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    run = tmp_path / "run-fixture"
    run.mkdir()
    monkeypatch.setattr(bench, "new_run", Mock(return_value=run))
    monkeypatch.setattr(bench, "git_sha", Mock(return_value="git-fixture"))
    return run


def test_main_records_billable_time_for_completed_run(
    monkeypatch: pytest.MonkeyPatch, experiment_run: Path
) -> None:
    token_dir = experiment_run / "credential-directory"
    worker_log = experiment_run / "worker.log"
    monkeypatch.setattr(sys, "argv", ["cloudrun_bench.py", "e5", "--token-dir", str(token_dir)])
    monkeypatch.setattr(bench, "ROOT", experiment_run.parent)
    monkeypatch.setattr(bench, "TokenFile", Mock())
    monkeypatch.setattr(bench, "service_url", Mock(return_value="https://backend.example.invalid"))
    monkeypatch.setattr(bench, "reset_stack", Mock())
    monkeypatch.setattr(bench, "cmd_e5", Mock(return_value=experiment_run))
    monkeypatch.setattr(bench, "worker_logs", Mock(return_value="saved worker output\n"))
    monkeypatch.setattr(bench, "random", SimpleNamespace(seed=Mock()))
    monkeypatch.setattr(bench, "time", SimpleNamespace(time=Mock(side_effect=[100, 102, 102]), sleep=Mock()))
    monkeypatch.setattr(bench, "sh", Mock(return_value="fixture"))

    def billable_seconds(start: int, end: int, token: str) -> float:
        assert worker_log.read_text() == "saved worker output\n"
        assert (start, end, token) == (40000, 102000, "fixture")
        return 50.5

    monkeypatch.setattr(bench, "billable_seconds", billable_seconds)

    assert bench.main() == 0
    billing = json.loads((experiment_run / "billable.json").read_text())
    assert billing == {
        "window_start_ms": 40000,
        "window_end_ms": 102000,
        "billable_instance_seconds": 50.5,
        "metric": "run.googleapis.com/container/billable_instance_time",
    }


@pytest.mark.parametrize(
    ("pages", "total"),
    [
        ([{}], 0.0),
        ([
            {"timeSeries": [{"points": [{"value": {"doubleValue": 12.5}},
                                        {"value": {"int64Value": "7"}}]}], "nextPageToken": "page-two"},
            {"timeSeries": [{"points": [{"value": {"doubleValue": 0.25}}]}]},
        ], 19.75),
    ],
)
def test_billable_seconds_sums_delta_pages(
    pages: list[dict[str, object]], total: float, monkeypatch: pytest.MonkeyPatch
) -> None:
    responses = [Mock(**{"json.return_value": page}) for page in pages]
    get = Mock(side_effect=responses)
    monkeypatch.setattr(bench, "requests", SimpleNamespace(get=get))
    monkeypatch.setattr(bench, "SERVICE", "s2z-fixture-lane")

    assert bench.billable_seconds(0, 60000, "fixture") == total

    params = [item.kwargs["params"] for item in get.call_args_list]
    assert [item.get("pageToken") for item in params] == [None, "page-two"][:len(pages)]
    assert all(item["interval.startTime"] == "1970-01-01T00:00:00Z" for item in params)
    assert all(item["interval.endTime"] == "1970-01-01T00:01:00Z" for item in params)
    assert all('resource.labels.service_name="s2z-fixture-lane"' in item["filter"] for item in params)
    for response in responses:
        response.raise_for_status.assert_called_once_with()


def test_billing_uses_same_window_for_always_on(
    monkeypatch: pytest.MonkeyPatch, experiment_run: Path
) -> None:
    args = argparse.Namespace(start_ms=0, end_ms=1200000, seed=42, variant="hf",
                              model="qwen2.5-1.5b", eager=True)
    monkeypatch.setattr(bench, "sh", Mock(return_value="fixture"))
    read_billable_seconds = Mock(return_value=600)
    monkeypatch.setattr(bench, "billable_seconds", read_billable_seconds)

    bench.cmd_billing(args, Mock())

    read_billable_seconds.assert_called_once_with(args.start_ms, args.end_ms, "fixture")
    bill = json.loads((experiment_run / "billing.json").read_text())
    assert bill["wall_seconds"] == 1200
    assert bill["gpu_hours"] == 0.167
    assert bill["usd_per_instance_second"] == pytest.approx(0.0003947)
    assert bill["computed_usd_scale_to_zero"] == 0.24
    assert bill["computed_usd_always_on"] == 0.47
