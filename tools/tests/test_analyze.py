import csv
import json
from collections.abc import Sequence
from pathlib import Path

import pytest

from analyze import analyze_run


def write_csv(path: Path, fields: Sequence[str], rows: Sequence[Sequence[object]]) -> None:
    with path.open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(fields)
        writer.writerows(rows)


def fixture(
    path: Path,
    jobs: Sequence[Sequence[object]] = (),
    metrics: Sequence[Sequence[object]] = (),
) -> None:
    write_csv(path / "jobs.csv", ("job_id", "phase", "status", "enqueued_at", "first_token_at",
                                 "finished_at"), jobs)
    write_csv(path / "metrics.csv", ("observed_at_ms", "ready", "worker_nodes"), metrics)


def test_analyze_splits_latency_and_integrates_left_samples(tmp_path: Path) -> None:
    fixture(tmp_path, [
        ("a", "warm", "done", 250, 300, 400),
        ("b", "warm", "done", 500, 600, 750),
        ("c", "cold", "done", 1000, 1120, 1300),
        ("d", "cold", "failed", "", "", ""),
    ], [(0, 2, 1), (1500, 1, 1), (2200, 0, 0)])
    result = analyze_run(tmp_path)
    assert result["warm"] == {"jobs": 2, "done": 2, "latency_samples": 2, "ttft_samples": 2,
                              "latency_p50_ms": 200, "latency_p95_ms": 245,
                              "ttft_p50_ms": 75, "ttft_p95_ms": 97.5}
    assert result["cold"]["latency_p95_ms"] == 300
    assert result["cold"]["jobs"] == 2
    assert result["replica_seconds"] == 3.7
    assert result["node_seconds"] == 2.2
    assert json.loads((tmp_path / "summary.json").read_text()) == result
    assert "245" in (tmp_path / "summary.md").read_text()
    with pytest.raises(FileExistsError):
        analyze_run(tmp_path)


def test_analyze_empty_and_single_sample(tmp_path: Path) -> None:
    fixture(tmp_path, metrics=[(100, 5, 3)])
    result = analyze_run(tmp_path)
    assert result["warm"]["latency_p50_ms"] is None
    assert result["cold"]["ttft_samples"] == 0
    assert result["replica_seconds"] is None and result["node_seconds"] is None


@pytest.mark.parametrize("metrics", [
    [(100, 0, 0), (100, 1, 1)],
    [(200, 0, 0), (100, 1, 1)],
    [(100, -1, 0)],
])
def test_analyze_rejects_invalid_metric_samples(
    tmp_path: Path, metrics: list[tuple[int, int, int]],
) -> None:
    fixture(tmp_path, metrics=metrics)
    with pytest.raises(ValueError):
        analyze_run(tmp_path)
    assert not (tmp_path / "summary.json").exists()


def test_analyze_rejects_repeated_job_id(tmp_path: Path) -> None:
    fixture(tmp_path, [("a", "warm", "done", 0, 0, 0), ("a", "cold", "done", 0, 0, 0)])
    with pytest.raises(ValueError, match="Duplicate job ID"):
        analyze_run(tmp_path)


def test_analyze_preserves_existing_report_and_cleans_its_partial_write(tmp_path: Path) -> None:
    fixture(tmp_path)
    existing = tmp_path / "summary.md"
    existing.write_text("Previous report")
    with pytest.raises(FileExistsError):
        analyze_run(tmp_path)
    assert existing.read_text() == "Previous report"
    assert not (tmp_path / "summary.json").exists()


def test_analyze_rejects_timestamps_out_of_order(tmp_path: Path) -> None:
    fixture(tmp_path, [("a", "cold", "done", 100, 101, 99)])
    with pytest.raises(ValueError, match="precedes enqueue"):
        analyze_run(tmp_path)
