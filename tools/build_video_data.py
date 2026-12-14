"""Build video/src/data.json from the results files cited in docs/numbers.md.

Every value carries its exact source value, a display string and the source path.
The build fails if any file or field is missing.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent

GKE_E3 = [
    ("pod kills", "results/gke/e3/kill/20261129T213512Z-e316b3d2/outcome.json"),
    ("forced scale-down", "results/gke/e3/scaledown/20261129T215402Z-bde4c773/outcome.json"),
    ("VM deletion", "results/gke/e3/node-delete/20261129T220907Z-3c7a9f4d/outcome.json"),
]
CR_E3 = "results/cloudrun-gpu/e3/20261203T060500Z-febab646/summary.json"
COLD_CMP = "results/cloudrun-gpu/cold-comparison/20261203T194201Z-da9784af/summary.json"
CR_E1 = "results/cloudrun-gpu/e1/20261202T221242Z-76c10ec5/summary.json"
CR_BEST = "results/cloudrun-gpu/e2b-eager/20261203T184913Z-9b27ef64/summary.json"
GKE_E2 = "results/gke/e2/summary.md"
E7 = "results/cloudrun-gpu/e7/20261203T035303Z-9a9d3b06/throughput.csv"
BILLING = "results/cloudrun-gpu/accounting/20261203T194533Z-2872acb3/billing.json"
E5 = "results/cloudrun-gpu/e5/20261203T030630Z-d8274296/summary.json"
E5B = "results/cloudrun-gpu/e5b/20261203T181328Z-ad410d8c/summary.json"

PHASES = [
    ("download", "download_s"),
    ("model load", "model_load_s"),
    ("torch.compile", "torch_compile_s"),
    ("graph capture", "graph_capture_s"),
    ("engine init", "init_engine_s"),
]


class MissingValue(Exception):
    """A required results file or field is absent."""


def fmt(value: float, places: int) -> str:
    q = Decimal(1).scaleb(-places)
    return str(Decimal(str(value)).quantize(q, rounding=ROUND_HALF_UP))


def entry(value: Any, display: str, source: str) -> dict[str, Any]:
    return {"value": value, "display": display, "source": source}


def load_json(root: Path, rel: str) -> dict[str, Any]:
    path = root / rel
    if not path.is_file():
        raise MissingValue(f"missing file: {rel}")
    data: dict[str, Any] = json.loads(path.read_text())
    return data


def field(data: dict[str, Any], rel: str, *keys: str) -> Any:
    cur: Any = data
    for key in keys:
        if not isinstance(cur, dict) or key not in cur:
            raise MissingValue(f"missing field {'.'.join(keys)} in {rel}")
        cur = cur[key]
    return cur


def gke_first_token_medians(root: Path) -> tuple[int, int]:
    path = root / GKE_E2
    if not path.is_file():
        raise MissingValue(f"missing file: {GKE_E2}")
    for line in path.read_text().splitlines():
        cells = [c.strip() for c in line.strip("|").split("|")]
        if cells and cells[0] == "Enqueue to first token":
            e1 = int(cells[1].split("/")[0])
            best = int(cells[4].split("/")[0])
            return e1, best
    raise MissingValue(f"missing row 'Enqueue to first token' in {GKE_E2}")


def seconds(ms: float) -> str:
    return fmt(ms / 1000, 1)


def build(root: Path) -> dict[str, Any]:
    runs = []
    lost = jobs = dup = 0
    for label, rel in GKE_E3:
        d = load_json(root, rel)
        n, lo, du = field(d, rel, "jobs"), field(d, rel, "lost"), field(d, rel, "duplicates")
        jobs, lost, dup = jobs + n, lost + lo, dup + du
        runs.append({"label": label, "jobs": entry(n, str(n), rel), "lost": entry(lo, str(lo), rel)})
    cr = load_json(root, CR_E3)
    n, lo = field(cr, CR_E3, "accepted"), field(cr, CR_E3, "lost")
    jobs, lost = jobs + n, lost + lo
    runs.append(
        {
            "label": "live GPU revision replacements",
            "jobs": entry(n, str(n), CR_E3),
            "lost": entry(lo, str(lo), CR_E3),
        }
    )
    kill_rel = GKE_E3[0][1]
    kill = load_json(root, kill_rel)
    all_sources = ", ".join([r for _, r in GKE_E3] + [CR_E3])

    cmp_ = load_json(root, COLD_CMP)
    rows = {r["label"]: r for r in field(cmp_, COLD_CMP, "rows")}
    base_label = "E1 · Hugging Face, default"
    best_label = field(cmp_, COLD_CMP, "best_setup")
    if base_label not in rows or best_label not in rows:
        raise MissingValue(f"missing cold-start rows in {COLD_CMP}")
    base_ms = rows[base_label]["median_ms"]
    best_ms = rows[best_label]["median_ms"]
    cr_pct = (base_ms - best_ms) / base_ms * 100

    e1, best = load_json(root, CR_E1), load_json(root, CR_BEST)
    phases = []
    for name, key in PHASES:
        b = field(e1, CR_E1, key, "median")
        o = field(best, CR_BEST, key, "median")
        if b is None:
            raise MissingValue(f"missing baseline phase {key} in {CR_E1}")
        phases.append(
            {
                "name": name,
                "baseline": entry(b, fmt(b, 1), CR_E1),
                "best": entry(o, "skipped" if o is None else fmt(o, 1), CR_BEST),
            }
        )

    g_e1, g_best = gke_first_token_medians(root)
    g_pct = (g_e1 - g_best) / g_e1 * 100

    path = root / E7
    if not path.is_file():
        raise MissingValue(f"missing file: {E7}")
    with path.open() as f:
        tput = [
            {
                "concurrency": entry(int(r["concurrency"]), r["concurrency"], E7),
                "tokens_per_s": entry(float(r["tokens_per_s"]), fmt(float(r["tokens_per_s"]), 1), E7),
            }
            for r in csv.DictReader(f)
        ]
    if not tput:
        raise MissingValue(f"no rows in {E7}")

    bill = load_json(root, BILLING)
    gpu_h = field(bill, BILLING, "gpu_hours")
    usd = field(bill, BILLING, "computed_usd_scale_to_zero")
    warm = field(load_json(root, E5), E5, "burst2", "p50_ms")
    cold = field(load_json(root, E5B), E5B, "burst2", "p50_ms")

    return {
        "reliability": {
            "jobs_total": entry(jobs, str(jobs), all_sources),
            "lost_total": entry(lost, str(lost), all_sources),
            "duplicates_gke": entry(dup, str(dup), ", ".join(r for _, r in GKE_E3)),
            "kill_jobs": entry(kill["jobs"], str(kill["jobs"]), kill_rel),
            "kill_lost": entry(kill["lost"], str(kill["lost"]), kill_rel),
            "kill_duplicates": entry(kill["duplicates"], str(kill["duplicates"]), kill_rel),
            "runs": runs,
        },
        "cold_cloudrun": {
            "baseline_ms": entry(base_ms, seconds(base_ms), COLD_CMP),
            "best_ms": entry(best_ms, seconds(best_ms), COLD_CMP),
            "best_label": entry(best_label, best_label, COLD_CMP),
            "pct_faster": entry(cr_pct, fmt(cr_pct, 0), COLD_CMP),
            "phases": phases,
        },
        "cold_gke": {
            "baseline_ms": entry(g_e1, fmt(g_e1 / 1000, 0), GKE_E2),
            "best_ms": entry(g_best, fmt(g_best / 1000, 0), GKE_E2),
            "pct_faster": entry(g_pct, fmt(g_pct, 0), GKE_E2),
        },
        "throughput": tput,
        "cost": {
            "gpu_hours": entry(gpu_h, fmt(gpu_h, 2), BILLING),
            "usd": entry(usd, fmt(usd, 2), BILLING),
            "warm_burst2_p50_ms": entry(warm, seconds(warm), E5),
            "cold_burst2_p50_ms": entry(cold, seconds(cold), E5B),
        },
    }


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", type=Path, default=ROOT)
    p.add_argument("--out", type=Path, default=ROOT / "video/src/data.json")
    args = p.parse_args(argv)
    try:
        data = build(args.root)
    except MissingValue as exc:
        print(f"build_video_data: {exc}", file=sys.stderr)
        return 1
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
