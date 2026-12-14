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
    assert d["throughput_speedup"]["display"] == "18.9"
    assert [t["tokens_per_s"]["display"] for t in d["throughput"]][::3] == ["49.5", "934.2"]


def test_fails_when_a_results_file_is_missing(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    shutil.copytree(bvd.ROOT / "results", root / "results")
    (root / bvd.BILLING).unlink()
    assert bvd.main(["--root", str(root), "--out", str(tmp_path / "d.json")]) == 1


def test_removed_phases_are_labelled_and_new_values_present() -> None:
    data = bvd.build(bvd.ROOT)
    best = {p["name"]: p["best"]["display"] for p in data["cold_cloudrun"]["phases"]}
    assert best["download"] == "removed: baked into image"
    assert best["torch.compile"] == "removed: eager mode"
    assert best["graph capture"] == "removed: eager mode"
    assert "skipped" not in best.values()
    t = data["throughput"]
    assert (t[0]["p50_ms"]["display"], t[-1]["p50_ms"]["display"]) == ("21.1", "3.0")
    assert data["cost"]["billed_usd"]["value"] == 0


def test_duplicate_count_includes_cloud_run(tmp_path: Path) -> None:
    root = tmp_path / "fixture"
    shutil.copytree(bvd.ROOT / "results", root / "results")
    path = (root / bvd.CR_E3).with_name("duplicates.json")
    path.write_text(json.dumps({**json.loads(path.read_text()), "duplicate_completions": 2}))
    assert bvd.build(root)["reliability"]["duplicates_total"]["value"] == 2


def test_hybrid_uses_raw_seconds_and_same_window_pricing():
    model = bvd.hybrid_model(bvd.ROOT)
    assert model["jobs"]["value"] == model["completed"]["value"] == 100
    assert model["batch_reduction"]["display"] == "44.8"
    assert model["window_minutes"]["display"] == "24.8"
    assert model["always_minutes"]["display"] == "99.3"
    assert model["hybrid_minutes"]["display"] == "66.0"
    assert model["always_usd"]["display"] == "2.35"
    assert model["hybrid_usd"]["display"] == "1.56"
    assert model["reduction"]["display"] == "33.6"
    assert model["warm"] == 1 and model["elastic"] == 3


def test_hybrid_rejects_a_mismatched_accounting_window(tmp_path):
    import pytest

    root = tmp_path / "repo"
    shutil.copytree(bvd.ROOT / "results", root / "results")
    file = root / bvd.BATCH_BILLING
    file.write_text(json.dumps({**json.loads(file.read_text()), "start_ms": 0}))
    with pytest.raises(bvd.MissingValue, match="window"):
        bvd.hybrid_model(root)


def test_v11_uses_paired_telemetry():
    from hybrid_results import summarize
    original = summarize(bvd.ROOT / bvd.PAIRED)
    data = bvd.build(bvd.ROOT)["hybrid"]
    assert data["chat_ms"]["value"] == original["chat"]["p50_ms"]
    assert data["reduction"]["value"] == original["meter"]["savings_pct"]
    assert data["included"] == original["meter"]["minutes"]
    assert data["jobs"] == 200
    assert data["baseline_min"]["value"] == original["meter"]["baseline_seconds"]/60
    assert data["hybrid_min"]["value"] == original["meter"]["hybrid_seconds"]/60
    assert "usd" not in json.dumps(data)


def test_lifecycle_respects_shutdown_and_restart():
    import pytest

    src=bvd.ROOT/"results/cloudrun-gpu/hybrid/s2z-pair-1defff414a"
    logs=json.loads((src/"lifecycle.json").read_text())
    first,ready,sleep,second,ready2=bvd.lifecycle(logs,src.name+"-elastic",1797229020000)
    assert 0<first<ready<sleep<second<ready2<1440
    with pytest.raises(bvd.MissingValue):
        bvd.lifecycle([],src.name+"-elastic",1797229020000)


def test_elastic_retry_count():
    assert bvd.retries(bvd.ROOT)["value"] == 0


def test_controller_replay():
    m=bvd.paired_result(bvd.ROOT)
    assert 0 < m["idle"] < 60 and m["old_idle"] == 19
    assert m["warm_old"] == "1.26"
    assert m["chat_p95"]["value"] >= m["chat_ms"]["value"]


def test_baked_comparison():
    m=bvd.paired_result(bvd.ROOT)
    assert m["old_median"]==137
    assert m["old_chat"]==413
    assert m["old_chat_p95"]==616
    assert m["observed"] + m["off"]==24


def test_baked_requires_eager(monkeypatch):
    import pytest

    read = bvd.load_json
    def missing_eager(root, path):
        data = read(root, path)
        if path.endswith("/services.json"):
            return json.loads(json.dumps(data).replace(",--enforce-eager", ""))
        return data
    monkeypatch.setattr(bvd, "load_json", missing_eager)
    with pytest.raises(bvd.MissingValue, match="baked eager"):
        bvd.paired_result(bvd.ROOT)
