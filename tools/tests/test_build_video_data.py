import json
import shutil
from pathlib import Path

import build_video_data as bvd


def test_builds_expected_values_from_repo_results(tmp_path: Path) -> None:
    out = tmp_path / "data.json"
    assert bvd.main(["--out", str(out)]) == 0
    d = json.loads(out.read_text())
    assert d["reliability"]["jobs_total"]["display"] == "800"
    assert d["reliability"]["lost_total"]["value"] == 0
    assert d["cold_cloudrun"]["baseline_ms"]["display"] == "175.8"
    assert d["cold_cloudrun"]["best_ms"]["display"] == "69.0"
    assert d["cold_cloudrun"]["pct_faster"]["display"] == "61"
    assert d["cold_gke"]["pct_faster"]["display"] == "43"
    assert d["cost"]["gpu_hours"]["display"] == "10.07"
    assert d["cost"]["usd"]["display"] == "14.30"
    assert [t["tokens_per_s"]["display"] for t in d["throughput"]][::3] == ["49.5", "934.2"]


def test_fails_when_a_results_file_is_missing(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    shutil.copytree(bvd.ROOT / "results", root / "results")
    (root / bvd.BILLING).unlink()
    assert bvd.main(["--root", str(root), "--out", str(tmp_path / "d.json")]) == 1
