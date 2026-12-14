import json
from unittest.mock import Mock

import pytest

import hybrid_meter as meter

MIN = 60_000


def point(minute, seconds):
    return {
        "interval": {
            "startTime": f"1970-01-01T00:{minute-1:02d}:00.001Z",
            "endTime": f"1970-01-01T00:{minute:02d}:00Z",
        },
        "value": {"doubleValue": seconds},
    }


def series(name, *points):
    labels = {
        "project_id": meter.PROJECT,
        "location": meter.REGION,
        "service_name": name,
        "revision_name": name + "-001",
    }
    return {
        "resource": {"type": "cloud_run_revision", "labels": labels},
        "metric": {"type": meter.METRIC},
        "metricKind": "DELTA",
        "valueType": "DOUBLE",
        "points": points,
    }


def mock_api(monkeypatch, *pages):
    monkeypatch.setattr(meter, "sh", lambda *args: "test-only")
    get = Mock(side_effect=[Mock(json=Mock(return_value=p)) for p in pages])
    monkeypatch.setattr(meter.requests, "get", get)
    return get


def test_measure_paged_explicit_zero(monkeypatch, tmp_path):
    pages = [
        {"timeSeries": [series("chat", point(2, 60.01))], "nextPageToken": "p2"},
        {"timeSeries": [series("chat", point(1, 59.99))]},
        {"timeSeries": [series("batch", point(1, 45.5), point(2, 0))]},
    ]
    get = mock_api(monkeypatch, *pages)
    result = meter.measure("chat", "batch", 0, 2 * MIN, tmp_path)
    assert result["wall_seconds"] == 120
    assert result["billable_instance_seconds"] == 165.5
    assert result["batch_seconds"] == 45.5
    assert get.call_args_list[1].kwargs["params"]["pageToken"] == "p2"
    assert 'resource.labels.location="' + meter.REGION + '"' in get.call_args.kwargs["params"]["filter"]
    assert json.loads((tmp_path / "meter.json").read_text()) == result
    assert "test-only" not in (tmp_path / "monitoring.json").read_text()


@pytest.mark.parametrize(
    "bad",
    [
        [],
        [series("batch", point(1, 50))],
        [series("batch", point(1, 60), point(1, 60), point(2, 60))],
        [series("batch", point(1, -1), point(2, 60))],
        [series("batch", point(1, float("nan")), point(2, 60))],
        [series("other", point(1, 10), point(2, 60))],
        [series("batch", point(1, 60), point(2, 60)) | {"metricKind": "GAUGE"}],
        [series("batch", point(1, 60), point(2, 60)), series("batch", point(1, 0))],
        [
            series(
                "batch",
                point(1, 60),
                point(2, 60)
                | {"interval": {"startTime": "1970-01-01T00:01:12Z", "endTime": "1970-01-01T00:02:00Z"}},
            )
        ],
    ],
)
def test_refuses_incomplete_or_invalid(monkeypatch, tmp_path, bad):
    mock_api(monkeypatch, {"timeSeries": [series("chat", point(1, 60), point(2, 60))]}, {"timeSeries": bad})
    with pytest.raises(ValueError):
        meter.measure("chat", "batch", 0, 2 * MIN, tmp_path)
    assert (tmp_path / "monitoring.json").exists()
    assert not (tmp_path / "meter.json").exists()


def test_partial_response(monkeypatch, tmp_path):
    mock_api(monkeypatch, {"executionErrors": [{"message": "missing data"}]})
    with pytest.raises(ValueError):
        meter.measure("chat", "batch", 0, MIN, tmp_path)


@pytest.mark.parametrize(
    "args",
    [
        ("chat", "chat", 0, MIN),
        ("chat", "batch", 1, MIN),
        ("chat", "batch", 0, MIN + 1),
        ("chat", "batch", MIN, MIN),
        ("chat", 'bad"', 0, MIN),
    ],
)
def test_bad_window_or_name(args, tmp_path, monkeypatch):
    monkeypatch.setattr(meter, "sh", lambda *args: pytest.fail("invalid input reached gcloud"))
    with pytest.raises(ValueError):
        meter.measure(*args, tmp_path)


def test_compare():
    fixed = {
        "start_ms": 0,
        "end_ms": 2 * MIN,
        "wall_seconds": 120,
        "chat_seconds": 120,
        "batch_seconds": 120,
        "billable_instance_seconds": 240,
    }
    hybrid = dict(fixed, start_ms=2 * MIN, end_ms=4 * MIN, batch_seconds=60, billable_instance_seconds=180)
    assert meter.compare(fixed, hybrid) == {"saved_seconds": 60, "savings_pct": 25}
    with pytest.raises(ValueError):
        meter.compare(fixed, dict(hybrid, wall_seconds=150))
    with pytest.raises(ValueError):
        meter.compare(hybrid, fixed)


def test_paired_requires_one_chat_stream():
    a = dict(
        chat="live",
        batch="fixed",
        start_ms=0,
        end_ms=MIN,
        wall_seconds=60,
        chat_seconds=60,
        batch_seconds=60,
        billable_instance_seconds=120,
    )
    b = dict(a, batch="elastic", batch_seconds=30, billable_instance_seconds=90)
    assert meter.paired(a, b)["savings_pct"] == 25
    for change in (
        dict(chat="another"),
        dict(start_ms=MIN, end_ms=2 * MIN),
        dict(batch="fixed"),
        dict(chat_seconds=61, billable_instance_seconds=91),
    ):
        with pytest.raises(ValueError):
            meter.paired(a, dict(b, **change))


def test_only_compare_minutes_reported_by_all_three():
    lanes = dict(chat="live", warm="base", elastic="batch")
    data = {name: [series(name, point(1, 60), point(2, 60), point(3, 60))] for name in lanes.values()}
    data["batch"] = [series("batch", point(1, 60), point(2, 0))]
    result = meter.matched(lanes, data, 0, 3 * MIN)
    assert result["minutes"] == 2
    assert result["excluded_end_ms"] == [3 * MIN]
    assert result["saved_seconds"] == 60
    assert result["savings_pct"] == 25
    assert result["hybrid_seconds"] == 180
    assert result["baseline_seconds"] == 240
    with pytest.raises(ValueError):
        meter.matched(lanes, dict(data, batch=[]), 0, 3 * MIN)
    with pytest.raises(ValueError):
        meter.matched(lanes, dict(data, batch=[series("batch", point(2, 0), point(2, 30))]), 0, 3 * MIN)


def test_matched_rejects_a_cold_control():
    names = dict(chat="live", warm="base",elastic="batch")
    data={name:[series(name,point(1,60))] for name in names.values()}
    with pytest.raises(ValueError):
        meter.matched(names,dict(data,base=[series("base",point(1,30))]),0,MIN)
