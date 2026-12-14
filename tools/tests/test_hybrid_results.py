import pytest
from hybrid_results import verify_trace


def trace():
    rows = [
        dict(
            lane=lane,
            index=i,
            scheduled_s=at,
            sent_s=at + 0.02,
            latency_ms=100 + i,
            job_id=f"{lane}-{i}",
            status="done",
        )
        for lane in ("chat", "control", "batch")
        for i in range(100)
        for at in [i * 14.3 if lane == "chat" else 1080 * int(i >= 50)]
    ]
    return dict(
        rows=rows,
        counts=dict(chat=100, elastic=100, warm=100),
        valid=True,
        start_unix_s=60.002,
        duration_s=1440,
        second_burst_s=1080,
        chat_interval_s=14.3,
    )


def test_summary():
    result = verify_trace(trace(), 60000, 1500000)
    assert result["chat"]["p95_ms"] == 194
    assert result["batch"]["done"] == 100
    assert result["batch_second"]["p50_ms"] == 174
    assert result["max_dispatch_lag_s"] < 0.03


@pytest.mark.parametrize(
    "change",
    [
        dict(job_id="batch-1"),
        dict(latency_ms=-1),
        dict(status="failed"),
        dict(sent_s=10),
        dict(index=1),
        dict(lane="unknown"),
    ],
)
def test_invalid_trace(change):
    raw = trace()
    with pytest.raises(ValueError):
        verify_trace(dict(raw, rows=[dict(raw["rows"][0], **change), *raw["rows"][1:]]), 60000, 1500000)


def test_paired_artifacts(tmp_path):
    import json
    import hybrid_results as hr
    from hybrid_meter import PROJECT, REGION, METRIC, _utc

    names = {lane: lane + "-test" for lane in ("chat", "elastic", "warm")}

    def service(lane):
        return dict(
            service=names[lane],
            image="same",
            revision=lane,
            args=[
                "--gpu=1",
                "--gpu-type=nvidia-l4",
                "--max-instances=1",
                f"--min-instances={int(lane!='elastic')}",
            ],
        )

    def point(t, seconds):
        return dict(
            interval=dict(startTime=_utc(t - 60000).isoformat(), endTime=_utc(t).isoformat()),
            value=dict(doubleValue=seconds),
        )

    def series(lane, name):
        return [
            dict(
                resource=dict(
                    type="cloud_run_revision",
                    labels=dict(service_name=name, location=REGION, project_id=PROJECT, revision_name=lane),
                ),
                metric=dict(type=METRIC),
                metricKind="DELTA",
                valueType="DOUBLE",
                points=[
                    point(t, 60 if lane != "elastic" or t < 840000 else 0)
                    for t in range(120000, 1500001, 60000)
                ],
            )
        ]

    def save(name, data):
        (tmp_path / f"{name}.json").write_text(json.dumps(data))

    save("names", names)
    save("window", dict(start_ms=60000, end_ms=1500000))
    save("services", {lane: service(lane) for lane in names})
    save("trace", trace())
    save("monitoring", {name: series(lane, name) for lane, name in names.items()})
    result = hr.summarize(tmp_path)
    assert result["meter"]["savings_pct"] == 25
    assert result["batch_first"]["p50_ms"] == 124
    save("services", {lane: dict(service(lane), image=lane) for lane in names})
    with pytest.raises(ValueError):
        hr.summarize(tmp_path)


def test_confirmed_zero():
    from hybrid_results import stopped_minutes

    events = [
        dict(service="test", scaling=mode, started_ms=t, finished_ms=t + 1000)
        for mode, t in [("0", 20000), ("auto", 190000), ("0", 270000)]
    ]
    assert stopped_minutes(events, "test", [1, 5, 18, 192, 220, 268], 0, 360000) == [120000, 180000, 360000]
    with pytest.raises(ValueError):
        stopped_minutes(events, "other", [1, 5, 18, 192, 220, 268], 0, 360000)


@pytest.mark.parametrize("lane", ["warm", "elastic"])
def test_unknown_gaps_are_rejected(tmp_path, lane):
    import json, shutil
    import hybrid_results as h
    from pathlib import Path

    root = Path(__file__).resolve().parents[2] / "results/cloudrun-gpu/hybrid/s2z-pair-8257af54c7"
    shutil.copytree(root, tmp_path, dirs_exist_ok=True)
    file = tmp_path / "monitoring.json"
    data = json.loads(file.read_text())
    data[root.name + "-" + lane][0]["points"].pop(-1)
    file.write_text(json.dumps(data))
    with pytest.raises(ValueError):
        h.summarize(tmp_path)
