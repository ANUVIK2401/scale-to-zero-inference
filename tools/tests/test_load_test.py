from pathlib import Path

import pytest
import requests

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
