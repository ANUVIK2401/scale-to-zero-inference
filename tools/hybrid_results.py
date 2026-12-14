"""Recompute the paired comparison offline from raw responses and metering."""

import json
import sys
from pathlib import Path

from hybrid_meter import matched
from hybrid_trace import _summary
from load_test import write_json

LANES = ("chat", "batch", "control")


def verify_trace(trace, start_ms, end_ms):
    rows = trace["rows"]
    if (
        not trace["valid"]
        or trace["counts"] != {"elastic": 100, "chat": 100, "warm": 100}
        or abs(trace["start_unix_s"] * 1000 - start_ms) > 1000
        or trace["duration_s"] * 1000 != end_ms - start_ms
        or len(rows) != 300
        or len({r["job_id"] for r in rows}) != 300
        or {(r["lane"], r["index"]) for r in rows} != {(lane, i) for lane in LANES for i in range(100)}
    ):
        raise ValueError("Incomplete or unpaired run")
    for row in rows:
        i = row["index"]
        at = i * trace["chat_interval_s"] if row["lane"] == "chat" else trace["second_burst_s"] * int(i >= 50)
        finish = trace["start_unix_s"] * 1000 + row["sent_s"] * 1000 + row["latency_ms"]
        if (
            row["status"] != "done"
            or not row["job_id"]
            or row["scheduled_s"] != at
            or not 0 <= row["sent_s"] - at < 2
            or not 0 < row["latency_ms"]
            or not finish <= end_ms
        ):
            raise ValueError("Invalid result or missed schedule")
    grouped = {lane: [r for r in rows if r["lane"] == lane] for lane in LANES}
    return {
        **{lane: _summary(group) for lane, group in grouped.items()},
        **{
            lane + "_" + burst: _summary([r for r in grouped[lane] if (r["index"] >= 50) == second])
            for burst, second in [("first", False), ("second", True)]
            for lane in ("batch", "control")
        },
        "max_dispatch_lag_s": max(r["sent_s"] - r["scheduled_s"] for r in rows),
    }


def stopped_minutes(events, service, times, start_ms, end_ms):
    if [e["scaling"] for e in events] != ["0", "auto", "0"] or any(e["service"] != service for e in events):
        raise ValueError("Unverified scaling history")
    _, _, stop, restart, _, last = times
    a, b, c = events
    if start_ms + restart * 1000 < b["started_ms"]:
        raise ValueError("Unexpected start while disabled")
    windows = [
        (max(a["finished_ms"], start_ms + stop * 1000), b["started_ms"]),
        (max(c["finished_ms"], start_ms + last * 1000), end_ms),
    ]
    return [
        t
        for t in range(start_ms + 60000, end_ms + 1, 60000)
        if any(lo <= t - 60000 and t <= hi for lo, hi in windows)
    ]


def controlled_meter(root, names, window, meter):
    from build_video_data import lifecycle

    events = json.loads((root / "cooldown.json").read_text())
    times = lifecycle(json.loads((root / "lifecycle.json").read_text()), names["elastic"], window["start_ms"])
    off = stopped_minutes(events, names["elastic"], times, **window)
    missing = meter["excluded_end_ms"]
    if not set(missing) <= set(off):
        raise ValueError("Unexplained meter gap")
    from hybrid_meter import _samples, _window

    data = json.loads((root / "monitoring.json").read_text())

    def seconds(lane):
        name = names[lane]
        samples = _samples(name, data[name], _window(**window))
        if lane != "elastic" and len(samples) != 24:
            raise ValueError("Incomplete warm meter")
        return sum(samples.values())

    totals = {k: seconds(k) for k in names}
    if min(totals["warm"], totals["chat"]) < 0.99 * 1440:
        raise ValueError("Warm lane inactive")
    base = totals["chat"] + totals["warm"]
    hybrid = totals["chat"] + totals["elastic"]
    return {
        **window,
        "minutes": 24,
        "observed_minutes": meter["minutes"],
        "confirmed_off_end_ms": missing,
        "seconds": totals,
        "baseline_seconds": base,
        "hybrid_seconds": hybrid,
        "saved_seconds": base - hybrid,
        "savings_pct": 100 * (base - hybrid) / base,
    }


def summarize(root: Path):
    def read(name):
        return json.loads((root / f"{name}.json").read_text())

    window = read("window")
    trace = read("trace")
    latencies = verify_trace(trace, **window)
    names, services = read("names"), read("services")
    raw = read("monitoring")
    if len({s["image"] for s in services.values()}) != 1:
        raise ValueError("Unmatched images")
    for lane, name in names.items():
        config = services[lane]
        minimum = int(lane != "elastic")
        flags = {"--gpu=1", "--gpu-type=nvidia-l4", "--max-instances=1", f"--min-instances={minimum}"}
        if (
            config["service"] != name
            or not flags.issubset(config["args"])
            or any(s["resource"]["labels"]["revision_name"] != config["revision"] for s in raw[name])
        ):
            raise ValueError("Incorrect service configuration or revision")
    meter = matched(names, raw, **window)
    if (root / "cooldown.json").exists():
        meter = controlled_meter(root, names, window, meter)
    return {
        **latencies,
        "meter": meter,
        "duration_s": trace["duration_s"],
        "second_burst_s": trace["second_burst_s"],
        "chat_interval_s": trace["chat_interval_s"],
    }


if __name__ == "__main__":
    root = Path(sys.argv[1])
    result = summarize(root)
    write_json(root / "summary.json", result)
    print({k: v for k, v in result.items() if k != "meter"})
