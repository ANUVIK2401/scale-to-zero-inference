import json
from collections.abc import Sequence
from pathlib import Path

import pytest

from summarize_cold_start import load_runs, main


def make_runs(root: Path, rows: Sequence[tuple[bool, int, int, int, int]]) -> Path:
    for index, (passed, node, pull, load, total) in enumerate(rows):
        run = root / f"run{index}"
        run.mkdir(parents=True)
        (run / "outcome.json").write_text(json.dumps({
            "passed": passed, "node_provisioning_ms": node, "image_pull_ms": pull,
            "model_load_ms": load, "cold_to_first_token_ms": total}))
    return root


def test_load_runs_skips_failed_runs(tmp_path: Path) -> None:
    root = make_runs(tmp_path / "e1", [(True, 1, 2, 3, 6), (False, 9, 9, 9, 99)])
    assert list(load_runs(root)) == ["run0"]


def test_summary_reports_median_max_and_change(tmp_path: Path) -> None:
    # Spec: E1 totals 10,20,30,40,50 (median 30, max 50); E2a totals 5,10,15,20,25 (median 15, max 25).
    e1 = make_runs(tmp_path / "e1", [(True, 1, v, 2, v * 10) for v in (1, 2, 3, 4, 5)])
    e2a = make_runs(tmp_path / "e2a", [(True, 1, v, 1, v * 5) for v in (1, 2, 3, 4, 5)])
    out = tmp_path / "summary.md"
    assert main([str(e1), str(e2a), "--out", str(out)]) == 0
    text = out.read_text()
    assert "| Image pull | 3 | 5 | 3 | 5 | 0 (+0.0%) |" in text
    assert "| Model load | 2 | 2 | 1 | 1 | -1 (-50.0%) |" in text
    assert "| Total (enqueue to first token) | 30 | 50 | 15 | 25 | -15 (-50.0%) |" in text


def test_even_run_count_gives_fractional_median(tmp_path: Path) -> None:
    e1 = make_runs(tmp_path / "e1", [(True, 1, 1, 1, t) for t in (10, 20)])
    e2a = make_runs(tmp_path / "e2a", [(True, 1, 1, 1, 10)])
    out = tmp_path / "summary.md"
    main([str(e1), str(e2a), "--out", str(out)])
    assert "| Total (enqueue to first token) | 15 | 20 | 10 | 10 | -5 (-33.3%) |" in out.read_text()


def test_refuses_to_overwrite_and_empty_input(tmp_path: Path) -> None:
    e1 = make_runs(tmp_path / "e1", [(True, 1, 1, 1, 1)])
    out = tmp_path / "summary.md"
    out.write_text("keep")
    with pytest.raises(SystemExit):
        main([str(e1), str(e1), "--out", str(out)])
    assert out.read_text() == "keep"
    empty = make_runs(tmp_path / "empty", [(False, 1, 1, 1, 1)])
    with pytest.raises(SystemExit):
        main([str(e1), str(empty), "--out", str(tmp_path / "other.md")])
