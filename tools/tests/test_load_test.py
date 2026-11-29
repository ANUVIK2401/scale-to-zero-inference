import csv
import json
import sys
from contextlib import nullcontext
from pathlib import Path

import pytest
import requests

import load_test
from load_test import collect_jobs, counter, read_job, run_burst, submit_jobs, summarize


def response(status: int, body: str = "") -> requests.Response:
    result = requests.Response()
    result.status_code = status
    result._content = body.encode()
    return result


def test_submission_records_ids(monkeypatch: pytest.MonkeyPatch) -> None:
    replies = iter([
        response(202, '{"job_id":"one"}'),
        response(202, '{"job_id":"two"}'),
    ])
    session = requests.Session()
    monkeypatch.setattr(session, "post", lambda *args, **kwargs: next(replies))
    assert submit_jobs(session, "http://gateway", 2, 42, "run", 4) == ["one", "two"]
    assert submit_jobs(session, "http://gateway", 0, 42, "run", 4) == []


def test_submission_rejects_duplicate_ids(monkeypatch: pytest.MonkeyPatch) -> None:
    session = requests.Session()
    monkeypatch.setattr(session, "post", lambda *a, **k: response(202, '{"job_id":"one"}'))
    with pytest.raises(ValueError, match="Duplicate job ID"):
        submit_jobs(session, "http://gateway", 2, 42, "run", 4)


def test_collect_distinguishes_loss_and_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    session = requests.Session()
    responses = {
        "done": response(200, '{"status":"done","timings":{"finished_at":42},"attempts":1}'),
        "gone": response(404),
        "busy": response(200, '{"status":"running"}'),
    }
    monkeypatch.setattr(session, "get", lambda url, **kwargs: responses[url.rsplit("/", 1)[1]])
    now = 0.0

    def sleep(seconds: float) -> None:
        nonlocal now
        now += seconds

    rows = collect_jobs(session, "http://gateway", ["done", "gone", "busy"], 1, clock=lambda: now,
                        sleep=sleep)
    assert rows[0]["finished_at"] == 42
    assert summarize(rows) == {"jobs": 3, "done": 1, "failed": 0, "dead": 0,
                               "lost": 1, "unresolved": 1}


def test_counter_matches_name_exactly() -> None:
    assert counter("duplicates 3\nduplicates_other 99\n", "duplicates") == 3
    assert counter("duplicates_other 99\n", "duplicates") == 0


def test_finished_without_output_has_no_ttft(monkeypatch: pytest.MonkeyPatch) -> None:
    session = requests.Session()
    finished = response(200, '{"status":"done","output":"","timings":{"first_token_at":42,"finished_at":42}}')
    monkeypatch.setattr(session, "get", lambda *a, **k: finished)
    assert read_job(session, "http://gateway", "one")["first_token_at"] is None


def test_invalid_burst_fails_before_request() -> None:
    with pytest.raises(ValueError, match="nonnegative"):
        submit_jobs(requests.Session(), "http://gateway", -1, 42, "run", 4)


def test_poll_stops_at_deadline_between_requests(monkeypatch: pytest.MonkeyPatch) -> None:
    session = requests.Session()
    requested: list[float] = []

    def get(url: str, *, timeout: float) -> requests.Response:
        requested.append(timeout)
        raise requests.Timeout()

    monkeypatch.setattr(session, "get", get)
    ticks = iter([0.0, 0.0, 1.0])
    rows = collect_jobs(session, "http://gateway", ["one", "two"], 0.5,
                        clock=lambda: next(ticks), sleep=lambda seconds: None)
    assert requested == [0.5]
    assert summarize(rows)["unresolved"] == 2


def test_partial_submission_preserves_accepted_jobs(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    session = requests.Session()
    replies = iter([response(202, '{"job_id":"one"}'), response(503)])
    monkeypatch.setattr(session, "post", lambda *a, **k: next(replies))
    monkeypatch.setattr(session, "get", lambda *a, **k: response(200, '{"status":"done"}'))
    rows = run_burst(session, "http://gateway", tmp_path, 2, 42, 4, 1)
    assert summarize(rows)["done"] == 1
    assert (tmp_path / "accepted.csv").read_text().splitlines() == ["job_id", "one"]
    assert (tmp_path / "submission_error.json").is_file()


@pytest.mark.parametrize("idle", [0, 600])
def test_gke_sequence_cli(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, idle: int) -> None:
    out = tmp_path / "new" / "run"
    events: list[tuple[str, object]] = []
    keys: list[str] = []
    session = requests.Session()

    def post(url: str, *, json: dict, headers: dict, timeout: int) -> requests.Response:
        assert url == "http://127.0.0.1:28080/v1/jobs"
        events.append(("post", json["messages"][0]["content"]))
        keys.append(headers["Idempotency-Key"])
        return response(202, f'{{"job_id":"job-{len(keys)}"}}')

    def get(url: str, *, timeout: float) -> requests.Response:
        events.append(("get", url.rsplit("/", 1)[-1]))
        return response(200, '{"status":"done","attempts":1,"output":"blue"}')

    monkeypatch.setattr(session, "post", post)
    monkeypatch.setattr(session, "get", get)
    monkeypatch.setattr(load_test, "local_session", lambda: nullcontext(session))
    monkeypatch.setattr(load_test.time, "sleep", lambda seconds: events.append(("idle", seconds)))
    monkeypatch.setattr(load_test, "git_sha", lambda: "fixture-sha")
    monkeypatch.setattr(sys, "argv", ["load_test.py", "--environment", "gke", "--burst-idle-burst",
                                     "--burst", "2", "--out", str(out), "--idle-seconds", str(idle)])

    assert load_test.main() == 0
    assert events == [
        ("post", "Name a color. Sample 1824."), ("post", "Name a color. Sample 409."),
        ("get", "job-1"), ("get", "job-2"), ("idle", idle),
        ("post", "Name a color. Sample 1824."), ("post", "Name a color. Sample 409."),
        ("get", "job-3"), ("get", "job-4"),
    ]
    assert len(set(keys)) == 4
    with (out / "jobs.csv").open() as file:
        assert [(row["phase"], row["job_id"], row["status"]) for row in csv.DictReader(file)] == [
            ("warm", "job-1", "done"), ("warm", "job-2", "done"),
            ("cold", "job-3", "done"), ("cold", "job-4", "done"),
        ]
    settings = json.loads((out / "settings.json").read_text())
    assert (settings["env"], settings["seed"], settings["idle_seconds"], settings["git_sha"]) == (
        "gke", 42, idle, "fixture-sha",
    )


@pytest.mark.parametrize("idle", ["-1", "nan", "inf", "0"])
def test_gke_rejects_invalid_idle_or_existing_out(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, idle: str,
) -> None:
    out = tmp_path if idle == "0" else tmp_path / "new"
    monkeypatch.setattr(sys, "argv", ["load_test.py", "--environment", "gke", "--burst-idle-burst",
                                     "--burst", "1", "--out", str(out), "--idle-seconds", idle])
    monkeypatch.setattr(load_test, "local_session", lambda: pytest.fail("gateway contacted"))

    with pytest.raises(SystemExit) as error:
        load_test.main()

    assert error.value.code == 2
    assert list(tmp_path.iterdir()) == []


def test_gke_partial_burst_stops_sequence_and_keeps_evidence(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    session = requests.Session()
    replies = iter([response(202, '{"job_id":"one"}'), response(503)])
    monkeypatch.setattr(session, "post", lambda *args, **kwargs: next(replies))
    monkeypatch.setattr(session, "get", lambda *args, **kwargs: response(200, '{"status":"done"}'))
    monkeypatch.setattr(load_test, "local_session", lambda: nullcontext(session))
    monkeypatch.setattr(load_test.time, "sleep", lambda seconds: pytest.fail("unexpected idle"))
    out = tmp_path / "run"
    monkeypatch.setattr(sys, "argv", ["load_test.py", "--environment", "gke", "--burst-idle-burst",
                                     "--burst", "2", "--out", str(out)])

    assert load_test.main() == 1
    with (out / "jobs.csv").open() as file:
        assert [(row["phase"], row["job_id"]) for row in csv.DictReader(file)] == [("warm", "one")]
    assert json.loads((out / "warm" / "submission_error.json").read_text())["accepted"] == 1
    assert (out / "settings.json").is_file()


def test_gke_rejects_gateway_with_userinfo(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    out = tmp_path / "run"
    monkeypatch.setattr(sys, "argv", ["load_test.py", "--environment", "gke", "--burst", "1",
                                     "--out", str(out), "--gateway", "http://user@example.invalid"])
    with pytest.raises(SystemExit) as error:
        load_test.main()
    assert error.value.code == 2
    assert not out.exists()


def test_gke_single_burst_uses_gateway_override_and_explicit_out(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    session = requests.Session()
    gateway = "http://127.0.0.1:39080"

    def post(url: str, **kwargs: object) -> requests.Response:
        assert url == f"{gateway}/v1/jobs"
        return response(202, '{"job_id":"primer"}')

    def get(url: str, **kwargs: object) -> requests.Response:
        assert url == f"{gateway}/v1/jobs/primer"
        return response(200, '{"status":"done"}')

    monkeypatch.setattr(session, "post", post)
    monkeypatch.setattr(session, "get", get)
    monkeypatch.setattr(load_test, "local_session", lambda: nullcontext(session))
    out = tmp_path / "primer"
    monkeypatch.setattr(sys, "argv", ["load_test.py", "--environment", "gke", "--burst", "1",
                                     "--out", str(out), "--gateway", gateway])
    assert load_test.main() == 0
    settings = json.loads((out / "settings.json").read_text())
    assert (settings["scenario"], settings["idle_seconds"], settings["gateway"]) == ("burst", None, gateway)
    with (out / "jobs.csv").open() as file:
        rows = list(csv.DictReader(file))
    assert len(rows) == 1 and rows[0]["job_id"] == "primer"
