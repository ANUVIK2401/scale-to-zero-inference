import json
from collections import Counter

import pytest
import requests

import hybrid_trace as trace


class Reply:
    def __init__(self, code, data):
        self.status_code = code
        self.data = data

    def json(self):
        return self.data


class Gateway:
    def __init__(self):
        self.calls = []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def post(self, url, *, json, **kwargs):
        self.calls.append((url, json))
        lane, index = json["messages"][0]["content"].rstrip(".").split()[-2:]
        uid = str(int(index) + (100 if lane == "chat" else 0))
        if url.endswith("/jobs"):
            return Reply(202, {"job_id": uid})
        return Reply(200, {"id": "chatcmpl-" + uid, "choices": [{"message": {"content": "red"}}]})

    def get(self, url, **kwargs):
        uid = url.split("?")[0].split("/")[-1]
        return Reply(200, {"job_id": uid, "status": "done", "output": "red", "attempts": 1})


def test_full_trace(monkeypatch):
    gateway = Gateway()
    monkeypatch.setattr(trace, "local_session", lambda: gateway)
    result = trace.run_trace("http://localhost/", 0.6, 0.18, 0.003)
    assert result["valid"]
    assert len(gateway.calls) == 200
    assert Counter(url for url, _ in gateway.calls) == {
        "http://localhost/v1/jobs": 100,
        "http://localhost/v1/chat/completions": 100,
    }
    assert all(p["temperature"] == 0 and p["max_tokens"] == 16 for _, p in gateway.calls)
    assert len({p["messages"][0]["content"] for _, p in gateway.calls}) == 200
    for lane in ["chat", "batch"]:
        assert result[lane]["done"] == result[lane]["total"] == 100
        assert result[lane]["p95_ms"] >= result[lane]["p50_ms"] >= 0
    assert [row["scheduled_s"] for row in result["rows"] if row["lane"] == "chat"] == [
        i * 0.003 for i in range(100)
    ]
    assert Counter(row["scheduled_s"] for row in result["rows"] if row["lane"] == "batch") == {
        0: 50,
        0.18: 50,
    }
    assert all(row["sent_s"] >= row["scheduled_s"] for row in result["rows"])
    json.dumps(result, allow_nan=False)


@pytest.mark.parametrize("args", [(0, 1, 2), (30, 30, 0.1), (30, 20, 1), (30, float("nan"), 0.1)])
def test_invalid_schedule(args):
    with pytest.raises(ValueError):
        trace.run_trace("http://localhost", *args)


def test_partial_and_failed_responses(monkeypatch):
    class BrokenGateway(Gateway):
        def post(self, url, **kwargs):
            self.calls.append(url)
            if url.endswith("/jobs"):
                return Reply(202, {"job_id": "abc"})
            if len(self.calls) % 2:
                raise requests.Timeout()
            return Reply(202, {"job_id": "late"})

        def get(self, url, **kwargs):
            return Reply(200, {"job_id": "abc", "status": "done", "output": ""})

    gateway = BrokenGateway()
    monkeypatch.setattr(trace, "local_session", lambda: gateway)
    result = trace.run_trace("http://localhost", 0.6, 0.18, 0.003)
    assert not result["valid"]
    assert len(gateway.calls) == 200
    assert result["chat"]["done"] == result["batch"]["done"] == 0
    assert result["chat"]["p95_ms"] is None
    assert {"Timeout", "http_202", "empty_output"} == {r["status"] for r in result["rows"]}


def test_nearest_rank():
    rows = [{"status": "done", "latency_ms": i} for i in range(1, 101)]
    assert trace._summary(rows) == {"total": 100, "done": 100, "p50_ms": 50, "p95_ms": 95}


@pytest.mark.parametrize(
    "code, data, expected",
    [
        (503, {}, "http_503"),
        (200, {"job_id": "wrong"}, "wrong_job"),
        (200, {"job_id": "abc", "status": "dead"}, "dead"),
    ],
)
def test_poll_failures(code, data, expected):
    class PollFailure(Gateway):
        def post(self, *args, **kwargs):
            return Reply(202, {"job_id": "abc"})

        def get(self, *args, **kwargs):
            return Reply(code, data)

    result = trace._infer(PollFailure(), "http://localhost", "batch", 1, trace.time.monotonic() + 10)
    assert result["status"] == expected


def test_deadline_before_post():
    gateway = Gateway()
    with pytest.raises(TimeoutError):
        trace._infer(gateway, "http://localhost", "chat", 1, 0)
    assert gateway.calls == []


def test_wait_then_complete():
    class Waiting(Gateway):
        def get(self, url, **kwargs):
            if not getattr(self, "waited", False):
                self.waited = True
                assert kwargs["params"] == {"wait": 30}
                return Reply(200, {"job_id": "1", "status": "running"})
            return super().get(url, **kwargs)

    result = trace._infer(Waiting(), "http://localhost", "batch", 1, trace.time.monotonic() + 45)
    assert result == {"job_id": "1", "status": "done", "attempts": 1}


def test_mirrored_batch(monkeypatch):
    gateway = Gateway()
    monkeypatch.setattr(trace, "local_session", lambda: gateway)
    result = trace.run_trace("http://live", 0.6, 0.2, 0.003, control="http://warm")
    assert result["control"]["done"] == 100
    assert Counter(url for url, _ in gateway.calls) == {
        "http://live/v1/jobs": 100,
        "http://live/v1/chat/completions": 100,
        "http://warm/v1/jobs": 100,
    }
    assert not result["valid"]  # fake reuses the same IDs across both batch lanes


def test_transient_poll_does_not_resubmit(monkeypatch):
    class Temporary(Gateway):
        def get(self, url, **kwargs):
            if not getattr(self, "failed", False):
                self.failed = True
                return Reply(503, {})
            return super().get(url, **kwargs)

    g = Temporary()
    result = trace._infer(g, "http://localhost", "batch", 1, trace.time.monotonic() + 20)
    assert result["status"] == "done" and result["poll_retries"] == 1
    assert len(g.calls) == 1
