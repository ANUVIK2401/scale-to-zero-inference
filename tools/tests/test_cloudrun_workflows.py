import csv
import json
from argparse import Namespace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

import cloudrun_bench as bench
from summarize_cloudrun import summarize


VOLUMES = [{"name": "weights-cache", "emptyDir": {"medium": "Memory", "sizeLimit": "4Gi"}},
           {"name": "weights", "csi": {"readOnly": True, "driver": "gcsfuse.run.googleapis.com"}}]


def start_log(timestamp: str) -> dict[str, str]:
    return {"timestamp": timestamp, "logName": "projects/test/logs/run.googleapis.com%2Fvarlog%2Fsystem",
            "textPayload": "Starting new instance. Reason: AUTOSCALING"}


def job(job_id: str, status: str, enqueue_ms: int, elapsed_ms: int) -> bench.Row:
    return {"job_id": job_id, "status": status, "attempts": 1, "created_at": enqueue_ms,
            "enqueued_at": enqueue_ms, "claimed_at": enqueue_ms,
            "first_token_at": enqueue_ms + elapsed_ms // 2 if status == "done" else None,
            "finished_at": enqueue_ms + elapsed_ms if status == "done" else None}


def accepted(job_id: str) -> Mock:
    return Mock(status_code=202, **{"json.return_value": {"job_id": job_id}})


@pytest.fixture
def lane(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> SimpleNamespace:
    clock = SimpleNamespace(seconds=100.0)

    def tick(seconds: float) -> None:
        clock.seconds += seconds

    def new_run(parent: Path) -> Path:
        run = parent / "fixed-run"
        run.mkdir(parents=True)
        return run

    gateway = Mock()
    args = Namespace(experiment="e2a", variant="gcs", model="qwen2.5-1.5b", eager=False,
                     seed=42, timeout=1200, runs=1, max_tokens=32, trial_timeout=420,
                     idle=1200, burst=50)
    desc = {"spec": {"containers": [{"image": "example.invalid/benchmark"}], "volumes": VOLUMES},
            "status": {"imageDigest": "example.invalid/benchmark@sha256:abc"}}

    def gcloud(*parts: str, **_kwargs: object) -> str:
        return json.dumps(desc) if parts[:2] == ("run", "revisions") else ""

    monkeypatch.setattr(bench, "gcloud", gcloud)
    monkeypatch.setattr(bench, "RESULTS", tmp_path)
    monkeypatch.setattr(bench, "new_run", new_run)
    monkeypatch.setattr(bench, "time", SimpleNamespace(time=lambda: clock.seconds, sleep=tick))
    monkeypatch.setattr(bench, "suffix", lambda tag: f"{tag}-fixed")
    monkeypatch.setattr(bench, "local_session", lambda: gateway)
    monkeypatch.setattr(bench, "git_sha", lambda: "fixed-sha")
    return SimpleNamespace(clock=clock, args=args, gateway=gateway,
                           instance=SimpleNamespace(path=tmp_path / "placeholder"))


@pytest.mark.parametrize("with_volumes", [True, False])
def test_deploy_records_revision_volumes(monkeypatch: pytest.MonkeyPatch, lane: SimpleNamespace,
                                         with_volumes: bool) -> None:
    if not with_volumes:
        desc = {"spec": {"containers": [{"image": "example.invalid/baked"}]}}
        monkeypatch.setattr(bench, "gcloud", lambda *_, **_kwargs: json.dumps(desc))
    revision = bench.deploy("gcs" if with_volumes else "baked", lane.args.model, False, "fixed")
    assert revision["volumes"] == (VOLUMES if with_volumes else [])


@pytest.mark.parametrize("enqueue_delta, valid",
                         [(-2001, False), (-2000, True), (2000, True), (2001, False), (None, False)])
def test_cold_start_validation_boundary(enqueue_delta: int | None, valid: bool) -> None:
    record = {**job("one", "done", 10_000, 10_000), "trial": 0, "revision": "example",
              "instances_before_job": 0,
              "instance_start_ms": 10_000 + enqueue_delta if enqueue_delta is not None else None}
    assert bench.phase_row(record)["valid"] is valid


def test_read_logs_filters_active_service_revision_and_start(monkeypatch: pytest.MonkeyPatch) -> None:
    logs = [start_log("1970-01-01T00:01:31Z")]
    cloud = Mock(return_value=json.dumps(logs))
    monkeypatch.setattr(bench, "gcloud", cloud)
    monkeypatch.setattr(bench, "SERVICE", "s2z-lane2-fixture")

    assert bench.read_logs("revision-fixture", 90_123) == logs
    cloud.assert_called_once_with(
        "logging", "read", 'resource.type="cloud_run_revision" AND resource.labels.service_name="s2z-lane2-fixture" '
        'AND resource.labels.revision_name="revision-fixture" AND timestamp>="1970-01-01T00:01:30Z"',
        "--format=json", "--order=asc", "--limit=5000",
    )


def test_cold_summary_excludes_prestarted_instance(monkeypatch: pytest.MonkeyPatch, lane: SimpleNamespace) -> None:
    mock_read_logs = Mock(side_effect=[[start_log("1970-01-01T00:01:52Z"), start_log("1970-01-01T00:01:55Z")],
                                       [start_log("1970-01-01T00:03:40Z")]])
    mock_job = Mock(side_effect=[{}, job("early", "done", 115_000, 600), job("valid", "done", 220_000, 240)])
    monkeypatch.setattr(bench, "read_logs", mock_read_logs)
    monkeypatch.setattr(bench, "one_job", mock_job)
    monkeypatch.setattr(bench, "service_url", lambda: "https://example.invalid")

    run = bench.cmd_cold(lane.args, lane.instance)
    outcome = summarize(run)

    assert (outcome["trials"], outcome["valid"], outcome["invalid_trials"]) == (2, 1, [0])
    assert outcome["first_token"] == {"median_ms": 120, "min_ms": 120, "max_ms": 120, "n": 1}


@pytest.mark.parametrize("last_status, finished, p95", [("done", 50, 48), ("failed", 49, 47)])
def test_e5b_records_job_counts_and_exact_cost_window(monkeypatch: pytest.MonkeyPatch, lane: SimpleNamespace,
                                                      last_status: str, finished: int, p95: int) -> None:
    args = Namespace(**{**vars(lane.args), "experiment": "e5b", "variant": "hf", "eager": True})
    lane.gateway.post.side_effect = [accepted(f"job-{i}") for i in range(100)]
    submissions = Mock(wraps=bench.submit_jobs)

    def collect(_session, _gateway, ids, _timeout):
        second = ids[0] == "job-50"
        now = int(lane.clock.seconds * 1000)
        lane.clock.seconds += 1 if second else 2
        return [job(job_id, last_status if job_id == "job-99" else "done", now, i)
                for i, job_id in enumerate(ids, start=1)]

    logs = [start_log("1970-01-01T00:01:55Z"), start_log("1970-01-01T00:21:57Z")]
    monkeypatch.setattr(bench, "one_job", Mock())
    monkeypatch.setattr(bench, "submit_jobs", submissions)
    monkeypatch.setattr(bench, "collect_jobs", collect)
    monkeypatch.setattr(bench, "read_logs", Mock(return_value=[*logs, logs[-1]]))

    run = bench.cmd_e5(args, lane.instance)
    summary = json.loads((run / "summary.json").read_text())
    assert summary["burst1"] == {"jobs": 50, "done": 50, "p50_ms": 25, "p95_ms": 48}
    assert summary["burst2"] == {"jobs": 50, "done": finished, "p50_ms": 25, "p95_ms": p95}
    assert summary["burst2_cold"] is True
    assert (summary["window_start_ms"], summary["burst1_end_ms"], summary["window_end_ms"]) == (
        115_000, 117_000, 1_318_000)
    assert [(call.args[2], call.args[3], call.args[5]) for call in submissions.call_args_list] == [
        (50, 42, 32), (50, 43, 32)]
    with (run / "burst2.csv").open() as data:
        assert [row["job_id"] for row in csv.DictReader(data)] == [f"job-{i}" for i in range(50, 100)]


def test_burst_rejects_duplicate_before_writing_results(lane: SimpleNamespace, tmp_path: Path) -> None:
    lane.gateway.post.return_value = accepted("duplicate")
    with pytest.raises(ValueError, match="Duplicate job ID"):
        bench.burst(lane.gateway, tmp_path, "burst1", 2, 42, 32, 1200)
    assert not (tmp_path / "burst1.csv").exists()
    lane.gateway.get.assert_not_called()


def test_empty_burst_writes_no_jobs(tmp_path: Path, lane: SimpleNamespace) -> None:
    rows = bench.burst(lane.gateway, tmp_path, "burst1", 0, 42, 32, 1200)
    assert bench.stats(rows) == {"jobs": 0, "done": 0, "p50_ms": None, "p95_ms": None}
    with (tmp_path / "burst1.csv").open() as data:
        assert list(csv.DictReader(data)) == []
    lane.gateway.post.assert_not_called()
    lane.gateway.get.assert_not_called()
