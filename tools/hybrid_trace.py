"""Open-loop 200-request trace for the hybrid gateway and its matched control.

Both lanes measure POST to observed completion on the client, including queueing
and any long-poll delay. A chat HTTP 202 misses the synchronous requirement.
"""

import math
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote, urlsplit

import requests

from load_test import local_session


def _summary(rows: list[dict]) -> dict:
    ms = sorted(row["latency_ms"] for row in rows if row["status"] == "done")

    def rank(p: float) -> float | None:
        return ms[math.ceil(len(ms) * p) - 1] if ms else None

    return {"total": len(rows), "done": len(ms), "p50_ms": rank(0.50), "p95_ms": rank(0.95)}


def _remaining(deadline: float) -> float:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError
    return remaining


def _infer(session, gateway: str, lane: str, index: int, deadline: float) -> dict:
    prompt = f"Name a color. Sample {lane} {index}."
    body = {"messages": [{"role": "user", "content": prompt}], "temperature": 0, "max_tokens": 16}
    path, expected = ("/v1/jobs", 202) if lane == "batch" else ("/v1/chat/completions", 200)
    response = session.post(gateway + path, json=body, timeout=_remaining(deadline), allow_redirects=False)
    if response.status_code != expected:
        return {"status": f"http_{response.status_code}"}
    data = response.json()
    if lane == "chat":
        content = data["choices"][0]["message"]["content"]
        return {
            "status": "done" if content else "empty_output",
            "job_id": data["id"].removeprefix("chatcmpl-"),
        }

    job_id = data["job_id"]
    if not isinstance(job_id, str) or not job_id:
        return {"status": "invalid_id"}
    url = f"{gateway}/v1/jobs/{quote(job_id, safe='')}"
    retries = 0
    while True:
        left = _remaining(deadline)
        wait = min(30, math.floor(left))
        response = session.get(url, params={"wait": wait}, timeout=left, allow_redirects=False)
        # Retry only idempotent status reads. Include all delays in observed latency.
        if response.status_code == 503 and retries < 3:
            time.sleep(min(_remaining(deadline), 0.25 * (2**retries) + (index % 10) * 0.01))
            retries += 1
            continue
        if response.status_code != 200:
            return {"status": f"http_{response.status_code}", "job_id": job_id}
        job = response.json()
        if job["job_id"] != job_id:
            return {"status": "wrong_job", "job_id": job_id}
        if job["status"] not in ("queued", "running"):
            status = "empty_output" if job["status"] == "done" and not job.get("output") else job["status"]
            return {
                "status": status,
                "job_id": job_id,
                "attempts": job.get("attempts"),
                **({"poll_retries": retries} if retries else {}),
            }
        if not wait:
            time.sleep(min(0.05, _remaining(deadline)))


def _request(gateway: str, lane: str, index: int, scheduled: float, start: float, deadline: float) -> dict:
    sent = time.monotonic()
    try:
        with local_session() as session:
            result = _infer(session, gateway, lane, index, deadline)
    except (
        requests.RequestException,
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        AttributeError,
        TimeoutError,
    ) as exc:
        result = {"status": type(exc).__name__}
    end = time.monotonic()
    return {
        **result,
        "status": "deadline" if end > deadline else result["status"],
        "lane": lane,
        "index": index,
        "scheduled_s": scheduled,
        "sent_s": sent - start,
        "latency_ms": (end - sent) * 1000,
    }


def run_trace(
    gateway: str,
    duration_s: float,
    second_burst_s: float,
    chat_interval_s: float,
    *,
    control: str | None = None,
) -> dict:
    """Keep the same observation window in both arms, even after the last response."""
    url = urlsplit(gateway)
    if url.scheme not in ("http", "https") or not url.hostname or url.username or url.query or url.fragment:
        raise ValueError("Expected an HTTP(S) gateway URL")
    if not all(math.isfinite(v) and v > 0 for v in (duration_s, second_burst_s, chat_interval_s)):
        raise ValueError("Trace times must be positive and finite")
    if max(second_burst_s, 99 * chat_interval_s) >= duration_s:
        raise ValueError("Every request must be scheduled before the deadline")
    schedule = sorted(
        [(i * chat_interval_s, "chat", i) for i in range(100)]
        + [(0 if i < 50 else second_burst_s, "batch", i) for i in range(100)]
    )
    start_unix_s, start = time.time(), time.monotonic()
    deadline = start + duration_s
    with ThreadPoolExecutor(max_workers=200) as pool:
        futures = []
        for offset, lane, index in schedule:
            time.sleep(max(0, offset - (time.monotonic() - start)))
            futures.append(pool.submit(_request, gateway.rstrip("/"), lane, index, offset, start, deadline))
            if control and lane == "batch":
                futures.append(pool.submit(_control, control, index, offset, start, deadline))
        rows = [f.result() for f in futures]
    time.sleep(max(0, deadline - time.monotonic()))
    ids = {r.get("job_id") for r in rows if r["status"] == "done" and r.get("job_id")}
    return {
        "valid": len(ids) == len(schedule) + (100 if control else 0),
        "start_unix_s": start_unix_s,
        "duration_s": duration_s,
        "second_burst_s": second_burst_s,
        "chat_interval_s": chat_interval_s,
        "chat": _summary([r for r in rows if r["lane"] == "chat"]),
        "batch": _summary([r for r in rows if r["lane"] == "batch"]),
        **({"control": _summary([r for r in rows if r["lane"] == "control"])} if control else {}),
        "rows": rows,
    }


def _control(gateway, index, offset, start, deadline):
    return {**_request(gateway, "batch", index, offset, start, deadline), "lane": "control"}
