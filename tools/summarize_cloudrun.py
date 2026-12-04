"""Recompute cold-start phases from a Cloud Run run folder's raw logs and write summary.json.

Usage: python summarize_cloudrun.py results/cloudrun-gpu/e1/<run_id>
Writes phases-final.csv and summary.json next to trials.csv; never edits the raw files.
"""

import csv
import json
import re
import statistics
import sys
from pathlib import Path

from cloudrun_bench import log_phases, phase_row
from load_test import write_json, write_rows

# vLLM v0.10.2 log lines that time its own boot steps (seconds).
MARKERS = {
    "download_s": r"Time spent downloading weights for \S+: ([0-9.]+) seconds",
    "model_load_s": r"Model loading took [0-9.]+ GiB and ([0-9.]+) seconds",
    "torch_compile_s": r"torch.compile takes ([0-9.]+) s in total",
    "graph_capture_s": r"Graph capturing finished in ([0-9.]+) secs",
    "init_engine_s": r"init engine \(profile, create kv cache, warmup model\) took ([0-9.]+) seconds",
}
PHASES = ("instance_start", "container_start", "vllm_ready", "first_token", "done", "start_to_first_token")


def parse(value: str) -> object:
    if value in ("", "None"):
        return None
    try:
        return int(value)
    except ValueError:
        return value


def summarize(run: Path) -> dict[str, object]:
    rows = []
    with (run / "trials.csv").open() as f:
        for raw in csv.DictReader(f):
            trial = {k: parse(v) for k, v in raw.items()}
            logs = json.loads((run / f"trial-{trial['trial']}-logs.json").read_text())
            text = "\n".join(str(e.get("textPayload") or "") for e in logs)
            marks = {k: (float(m.group(1)) if (m := re.search(rx, text)) else None) for k, rx in MARKERS.items()}
            rows.append({**phase_row({**trial, **log_phases(logs)}), **marks})
    write_rows(run / "phases-final.csv", rows, list(rows[0]))
    valid = [r for r in rows if r["valid"] and r["status"] == "done"]
    out: dict[str, object] = {"trials": len(rows), "valid": len(valid),
                              "invalid_trials": [r["trial"] for r in rows if not r["valid"]]}
    for phase in PHASES:
        values = [int(r[phase]) for r in valid if r[phase] is not None]
        out[phase] = {"median_ms": statistics.median(values) if values else None,
                      "min_ms": min(values, default=None), "max_ms": max(values, default=None), "n": len(values)}
    for mark in MARKERS:
        values = [float(r[mark]) for r in valid if r[mark] is not None]
        out[mark] = {"median": statistics.median(values) if values else None, "n": len(values)}
    billable = run / "billable.json"
    if billable.exists():
        out["billable_instance_seconds"] = json.loads(billable.read_text())["billable_instance_seconds"]
    write_json(run / "summary.json", out)
    return out


if __name__ == "__main__":
    print(json.dumps(summarize(Path(sys.argv[1])), indent=1))
