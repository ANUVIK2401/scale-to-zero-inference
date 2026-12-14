"""Real local gateway, isolated throwaway Redis. No cloud calls."""

import os
from contextlib import ExitStack
import pytest
import requests
import redis
import hybrid_pair as h


@pytest.mark.skipif(os.environ.get("HYBRID_E2E") != "1", reason="requires Rust binaries and local ports")
def test_two_queues(tmp_path, monkeypatch):
    monkeypatch.setenv("SYNC_TIMEOUT", "0")
    with ExitStack() as stack:
        h.setup(stack, tmp_path, str(tmp_path))
        body = dict(messages=[dict(role="user", content="test")])
        for lane, url in (("chat", "/v1/chat/completions"), ("elastic", "/v1/jobs")):

            def submit():
                return requests.post(h.LIVE + url, json=body, headers={"Idempotency-Key": "same"}, timeout=3)

            response = submit()
            assert response.status_code == 202
            job = response.json()["job_id"]
            assert submit().json()["job_id"] == job
            assert requests.get(h.LIVE + response.headers["location"], timeout=3).json()["job_id"] == job
            for other in h.LANES:
                db = redis.Redis.from_url(h.database(other))
                assert db.exists("job:" + job) == int(other == lane)
                if other == lane:
                    assert db.xlen("jobs") == 1
