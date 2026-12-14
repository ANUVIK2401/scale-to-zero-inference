"""Read matched Cloud Run L4 service windows. No price conversion or gap filling.

Use one fresh single-revision service per lane and one L4 per instance. Windows
are UTC (start, end] in milliseconds. Allow for Monitoring ingestion before use.
"""

import math
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

import requests

from cloudrun_bench import PROJECT, REGION, sh
from load_test import write_json

METRIC = "run.googleapis.com/container/billable_instance_time"
MINUTE = 60_000
SERVICE = re.compile(r"[a-z](?:[a-z0-9-]{0,47}[a-z0-9])?")


def _window(start_ms: int, end_ms: int) -> range:
    if any(type(t) is not int or t < 0 or t % MINUTE for t in (start_ms, end_ms)) or end_ms <= start_ms:
        raise ValueError("need a positive window on UTC minute boundaries")
    return range(start_ms + MINUTE, end_ms + MINUTE, MINUTE)


def _utc(ms: int) -> datetime:
    return datetime.fromtimestamp(ms // 1000, UTC)


def _fetch(service: str, start_ms: int, end_ms: int, token: str) -> list[dict]:
    params = {
        "filter": f'metric.type="{METRIC}" AND resource.type="cloud_run_revision" '
        f'AND resource.labels.service_name="{service}" AND resource.labels.location="{REGION}"',
        "interval.startTime": _utc(start_ms).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "interval.endTime": _utc(end_ms).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    url = f"https://monitoring.googleapis.com/v3/projects/{PROJECT}/timeSeries"
    series, pages = [], set()
    while True:
        response = requests.get(url, params=params, headers={"Authorization": f"Bearer {token}"}, timeout=30)
        response.raise_for_status()
        body = response.json()
        if body.get("executionErrors") or body.get("unreachable"):
            raise ValueError(f"{service}: incomplete monitoring response")
        series.extend(body.get("timeSeries", []))
        page = body.get("nextPageToken")
        if not page:
            return series
        if page in pages:
            raise ValueError("repeated monitoring page")
        pages.add(page)
        params = {**params, "pageToken": page}


def _point(point: dict) -> tuple[datetime, float]:
    interval = point["interval"]
    start = datetime.fromisoformat(interval["startTime"])
    end = datetime.fromisoformat(interval["endTime"])
    value = float(point["value"]["doubleValue"])
    # Monitoring stores consecutive DELTA intervals with a 1ms offset.
    if end - start not in (timedelta(minutes=1), timedelta(milliseconds=59_999)):
        raise ValueError("partial or misaligned billing interval")
    if not math.isfinite(value) or value < 0:
        raise ValueError("invalid seconds")
    return end, value


def _samples(service: str, series: list[dict], window: range) -> dict:
    expected = {_utc(t) for t in window}
    samples = {}
    revisions = set()
    for row in series:
        resource = row["resource"]
        labels = resource["labels"]
        if (
            resource["type"] != "cloud_run_revision"
            or labels["project_id"] != PROJECT
            or labels["location"] != REGION
            or labels["service_name"] != service
            or row["metric"]["type"] != METRIC
            or row["metricKind"] != "DELTA"
            or row["valueType"] != "DOUBLE"
        ):
            raise ValueError(f"{service}: unexpected metric or resource")
        revisions.add(labels["revision_name"])
        for point in row["points"]:
            end, seconds = _point(point)
            if end not in expected or end in samples:
                raise ValueError(f"{service}: unexpected or duplicate interval ending {end}")
            samples[end] = seconds
    # Explicit DELTA zero is valid. An absent point or a pair of zero-valued
    # instantaneous gauges cannot rule out an intervening start and shutdown.
    if len(revisions) != 1:
        raise ValueError(f"{service}: require one revision")
    return samples


def _seconds(service: str, series: list[dict], window: range) -> float:
    samples = _samples(service, series, window)
    missing = sorted({_utc(t) for t in window} - samples.keys())
    if missing:
        raise ValueError(f"{service}: require one revision and complete coverage, missing ends {missing}")
    return math.fsum(samples.values())


def measure(chat: str, batch: str, start_ms: int, end_ms: int, evidence_dir: Path) -> dict:
    """Save raw time series even if coverage fails. Only validated windows get a meter file."""
    window = _window(start_ms, end_ms)
    if chat == batch or not all(SERVICE.fullmatch(name) for name in (chat, batch)):
        raise ValueError("need distinct Cloud Run service names")
    token = sh("gcloud", "auth", "print-access-token").strip()
    data = {service: _fetch(service, start_ms, end_ms, token) for service in (chat, batch)}
    evidence_dir.mkdir(parents=True, exist_ok=True)
    meta = {
        "start_ms": start_ms,
        "end_ms": end_ms,
        "wall_seconds": len(window) * 60,
        "chat": chat,
        "batch": batch,
        "project": PROJECT,
        "region": REGION,
        "metric": METRIC,
    }
    write_json(evidence_dir / "monitoring.json", {**meta, "series": data})
    try:
        live = _seconds(chat, data[chat], window)
        queued = _seconds(batch, data[batch], window)
    except (KeyError, TypeError, OverflowError) as exc:
        raise ValueError("malformed Monitoring series") from exc
    result = {
        **meta,
        "chat_seconds": live,
        "batch_seconds": queued,
        "billable_instance_seconds": live + queued,
    }
    write_json(evidence_dir / "meter.json", result)
    return result


def compare(baseline: dict, hybrid: dict) -> dict:
    """Compare billable instance time only. The caller must also validate both job traces."""
    for arm in (baseline, hybrid):
        duration = len(_window(arm["start_ms"], arm["end_ms"])) * 60
        chat, batch = arm["chat_seconds"], arm["batch_seconds"]
        if (
            duration != baseline["wall_seconds"]
            or arm["wall_seconds"] != duration
            or not math.isfinite(chat + batch)
            or min(chat, batch) <= 0
            or chat + batch != arm["billable_instance_seconds"]
        ):
            raise ValueError("invalid or mismatched metering windows")
        # Allow small collection jitter, reject a missing warm lane.
        if chat < 0.99 * duration or (arm is baseline and batch < 0.99 * duration):
            raise ValueError("warm service time below 99% of window")
    total = baseline["billable_instance_seconds"]
    saved = total - hybrid["billable_instance_seconds"]
    return {"saved_seconds": saved, "savings_pct": 100 * saved / total}


def paired(baseline: dict, hybrid: dict) -> dict:
    """The two arms share one physical chat service in the very same window."""
    if baseline["batch"] == hybrid["batch"] or any(
        baseline[k] != hybrid[k] for k in ("chat", "chat_seconds", "start_ms", "end_ms")
    ):
        raise ValueError("Unmatched services or windows")
    return compare(baseline, hybrid)


def matched(names, data, start_ms, end_ms):
    """Use the intersection only. No interpolation or credit for absent samples."""
    window = _window(start_ms, end_ms)
    if len(set(names.values())) != 3:
        raise ValueError("Expected three services")
    points = {lane: _samples(name, data[name], window) for lane, name in names.items()}
    ends = [t for t in window if all(_utc(t) in samples for samples in points.values())]
    if not ends:
        raise ValueError("No comparable samples")
    totals = {lane: math.fsum(samples[_utc(t)] for t in ends) for lane, samples in points.items()}
    if not all(n > 0 for n in totals.values()):
        raise ValueError("Missing active time")
    if min(totals["chat"], totals["warm"]) < len(ends) * 60 * .99:
        raise ValueError("Warm service time below 99% of matched minutes")
    base = totals["chat"] + totals["warm"]
    hybrid = totals["chat"] + totals["elastic"]
    return {
        "start_ms": start_ms,
        "end_ms": end_ms,
        "minutes": len(ends),
        "excluded_end_ms": [t for t in window if t not in ends],
        "seconds": totals,
        "baseline_seconds": base,
        "hybrid_seconds": hybrid,
        "saved_seconds": base - hybrid,
        "savings_pct": (base - hybrid) * 100 / base,
        "samples": [
            dict(end_ms=t, **{lane: samples[_utc(t)] for lane, samples in points.items()}) for t in ends
        ],
    }


def collect(root: Path):
    import json

    names = json.loads((root / "names.json").read_text())
    window = json.loads((root / "window.json").read_text())
    if any(not SERVICE.fullmatch(name) for name in names.values()):
        raise ValueError("Invalid Cloud Run service")
    token = sh("gcloud", "auth", "print-access-token").strip()
    data = {name: _fetch(name, **window, token=token) for name in names.values()}
    write_json(root / "monitoring.json", data)
    result = matched(names, data, **window)
    write_json(root / "matched.json", result)
    print({k: v for k, v in result.items() if k != "samples"})


if __name__ == "__main__":
    import sys

    collect(Path(sys.argv[1]))
