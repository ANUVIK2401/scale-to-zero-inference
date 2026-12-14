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
BATCH_BILLING = "results/cloudrun-gpu/e4/20261203T184604Z-e796496d/billing.json"
E5B = "results/cloudrun-gpu/e5b/20261203T181328Z-ad410d8c/summary.json"

PREVIOUS = "results/cloudrun-gpu/hybrid/s2z-pair-8257af54c7"
PAIRED = "results/cloudrun-gpu/hybrid/s2z-pair-85af533c80"

PHASES = [
    ("download", "download_s"),
    ("model load", "model_load_s"),
    ("torch.compile", "torch_compile_s"),
    ("graph capture", "graph_capture_s"),
    ("engine init", "init_engine_s"),
]
# Why a phase has no best-setup timing: the best setup does not run it.
REMOVED = {
    "download_s": "removed: baked into image",
    "torch_compile_s": "removed: eager mode",
    "graph_capture_s": "removed: eager mode",
}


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


def hybrid_model(root: Path) -> dict[str, Any]:
    """Replay the measured single-instance E5b duty cycle on each elastic lane."""
    bill = load_json(root, BATCH_BILLING)
    run = load_json(root, E5B)
    wall = field(bill, BATCH_BILLING, "wall_seconds")
    active = field(bill, BATCH_BILLING, "billable_instance_seconds")
    rate = field(bill, BATCH_BILLING, "usd_per_instance_second")
    start, end = (field(run, E5B, f"window_{key}_ms") for key in ("start", "end"))
    if (start, end) != (bill.get("start_ms"), bill.get("end_ms")) or (end - start) / 1000 != wall:
        raise MissingValue("E5b and billing window mismatch")
    if not (0 < active <= wall and rate > 0 and run.get("burst2_cold") is True):
        raise MissingValue("Invalid E5b duration, rate, or cold-start state")
    jobs = sum(field(run, E5B, burst, "jobs") for burst in ("burst1", "burst2"))
    completed = sum(field(run, E5B, burst, "done") for burst in ("burst1", "burst2"))
    warm, elastic = 1, 3
    always = (warm + elastic) * wall
    hybrid = warm * wall + elastic * active
    model = f"{BATCH_BILLING} (modeled: {warm} warm, {elastic} at E5b utilization)"

    def metric(value: float, source: str = model, places: int = 1) -> dict[str, Any]:
        return entry(value, fmt(value, places), source)

    return {
        "warm": warm, "elastic": elastic,
        "jobs": metric(jobs, E5B, 0), "completed": metric(completed, E5B, 0),
        "window_minutes": metric(wall / 60, BATCH_BILLING),
        "active_minutes": metric(active / 60, BATCH_BILLING),
        "batch_reduction": metric(100 * (1 - active / wall), BATCH_BILLING),
        "always_minutes": metric(always / 60), "hybrid_minutes": metric(hybrid / 60),
        "always_usd": metric(always * rate, model, 2), "hybrid_usd": metric(hybrid * rate, model, 2),
        "reduction": metric(100 * (1 - hybrid / always)),
    }


def retries(root: Path) -> dict[str, Any]:
    source = f"{PAIRED}/retry-metrics.txt"
    try:
        text = (root / source).read_text()
        final = text.split('worker_jobs_completed_total{status="done"} 100\n')[1]
        count = sum(
            int(line.split()[-1])
            for line in final.splitlines()
            if line.startswith("worker_backend_retries_total{")
        )
    except (OSError, IndexError, ValueError) as exc:
        raise MissingValue("Missing completed elastic worker counters") from exc
    return entry(count, str(count), source)


def lifecycle(logs: list[dict], service: str, start_ms: int) -> list[float]:
    from datetime import datetime

    phases = ("Starting new instance", "Application startup complete", "Application shutdown complete")
    events = sorted(
        (datetime.fromisoformat(row["timestamp"]).timestamp() - start_ms / 1000, index)
        for row in logs
        if row["resource"]["labels"]["service_name"] == service
        for index, phrase in enumerate(phases)
        if phrase in row["textPayload"]
    )
    in_window = [(t, phase) for t, phase in events if 0 <= t < 1440]
    if [phase for _, phase in in_window] not in ([0, 1, 2, 0, 1],[0,1,2,0,1,2]):
        raise MissingValue("Expected two cold starts and an intervening shutdown")
    return [round(t, 3) for t, _ in in_window]


def paired_result(root: Path) -> dict[str, Any]:
    """Recompute from per-request records and matched meter readings."""
    from hybrid_results import summarize

    try:
        run = summarize(root / PAIRED)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise MissingValue(f"Invalid paired evidence in {PAIRED}: {exc}") from exc
    previous = summarize(root / PREVIOUS)
    services = load_json(root, f"{PAIRED}/services.json")
    configs = [service["args"] for service in services.values()]
    images = {service["image"] for service in services.values()}
    if len(configs) != 3 or len(images) != 1 or "@sha256:" not in next(iter(images)) or not all(
        any(arg.startswith("--args=--model=/models/Qwen2.5-1.5B-Instruct,")
            and "--enforce-eager" in arg.split(",") for arg in args) for args in configs
    ):
        raise MissingValue("Expected three baked eager deployments")
    def idle(folder):
        trace=load_json(root,folder+"/trace.json")
        times=lifecycle(load_json(root,folder+"/lifecycle.json"),Path(folder).name+"-elastic",
                        load_json(root,folder+"/window.json")["start_ms"])
        last=max(r["sent_s"]+r["latency_ms"]/1000 for r in trace["rows"] if r["lane"]=="batch" and r["index"]<50)
        return round(times[2]-last-(trace["start_unix_s"]%60))
    meter = run["meter"]
    if meter["minutes"] != 24 or meter["savings_pct"] <= 0:
        raise MissingValue("Review the reported time before narrating savings")
    rows = load_json(root, f"{PAIRED}/trace.json")["rows"]
    if (run["duration_s"], run["second_burst_s"], run["chat_interval_s"]) != (1440, 1080, 14.3):
        raise MissingValue("Check the scene timing against the new workload")

    def metric(value: float, places: int = 1, source: str = "trace.json") -> dict[str, Any]:
        return entry(value, fmt(value, places), f"{PAIRED}/{source}")

    return {
        "observed": meter["observed_minutes"],
        "off": len(meter["confirmed_off_end_ms"]),
        "old_median": round(previous["batch"]["p50_ms"] / 1000),
        "median": round(run["batch"]["p50_ms"] / 1000, 1),
        "old_chat": round(previous["chat"]["p50_ms"]),
        "old_chat_p95": round(previous["chat"]["p95_ms"]),
        "improvement": round(100 * (1 - run["batch"]["p50_ms"] / previous["batch"]["p50_ms"])),
        "idle":idle(PAIRED),"old_idle":idle(PREVIOUS),
        "warm_now":fmt(run["control"]["p50_ms"]/1000,2),
        "warm_old":fmt(previous["control"]["p50_ms"]/1000,2),
        "cold_p95":round(run["batch"]["p95_ms"]/1000),
        "old_p95":round(previous["batch"]["p95_ms"]/1000),
        "batch_pct":fmt(100*(1-meter["seconds"]["elastic"]/meter["seconds"]["warm"]),1),
        "retries": retries(root),
        "lifecycle": lifecycle(
            load_json(root, f"{PAIRED}/lifecycle.json"), Path(PAIRED).name + "-elastic", meter["start_ms"]
        ),
        "timeline": {
            lane: [
                {"at": round(r["sent_s"], 3), "done": round(r["sent_s"] + r["latency_ms"] / 1000, 3)}
                for r in rows
                if r["lane"] == lane
            ]
            for lane in ("chat", "batch")
        },
        "jobs": run["chat"]["done"] + run["batch"]["done"],
        "chat_ms": metric(run["chat"]["p50_ms"], 0),
        "chat_p95": metric(run["chat"]["p95_ms"], 0),
        "first": metric(run["batch_first"]["p50_ms"] / 1000),
        "second": metric(run["batch_second"]["p50_ms"] / 1000),
        "control_first": metric(run["control_first"]["p50_ms"] / 1000),
        "control_second": metric(run["control_second"]["p50_ms"] / 1000),
        "included": meter["minutes"],
        "baseline_min": metric(meter["baseline_seconds"] / 60, 1, "monitoring.json"),
        "hybrid_min": metric(meter["hybrid_seconds"] / 60, 1, "monitoring.json"),
        "reduction": metric(meter["savings_pct"], 1, "monitoring.json"),
        "saved": metric(meter["saved_seconds"] / 60, 1, "monitoring.json"),
        "chat_min": metric(meter["seconds"]["chat"] / 60, 1, "monitoring.json"),
    }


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
    cr_duplicates = str(Path(CR_E3).with_name("duplicates.json"))
    total_duplicates = dup + field(load_json(root, cr_duplicates), cr_duplicates, "duplicate_completions")
    duplicate_sources = ", ".join([r for _, r in GKE_E3] + [cr_duplicates])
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
        if o is None and key not in REMOVED:
            raise MissingValue(f"best phase {key} is null in {CR_BEST} with no known reason")
        phases.append(
            {
                "name": name,
                "baseline": entry(b, fmt(b, 1), CR_E1),
                "best": entry(o, REMOVED[key] if o is None else fmt(o, 1), CR_BEST),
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
                "p50_ms": entry(int(r["p50_ms"]), seconds(int(r["p50_ms"])), E7),
            }
            for r in csv.DictReader(f)
        ]
    if not tput:
        raise MissingValue(f"no rows in {E7}")
    speedup = tput[-1]["tokens_per_s"]["value"] / tput[0]["tokens_per_s"]["value"]

    bill = load_json(root, BILLING)
    gpu_h = field(bill, BILLING, "gpu_hours")
    usd = field(bill, BILLING, "computed_usd_scale_to_zero")
    label = field(bill, BILLING, "label")
    if label != "computed, not billed":
        raise MissingValue(f"billing label is {label!r} in {BILLING}; cannot claim $0 billed")
    warm = field(load_json(root, E5), E5, "burst2", "p50_ms")
    cold = field(load_json(root, E5B), E5B, "burst2", "p50_ms")

    return {
        "reliability": {
            "jobs_total": entry(jobs, str(jobs), all_sources),
            "lost_total": entry(lost, str(lost), all_sources),
            "duplicates_total": entry(total_duplicates, str(total_duplicates), duplicate_sources),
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
        "throughput_speedup": entry(speedup, fmt(speedup, 1), E7),
        "hybrid": paired_result(root),
        "cost": {
            "gpu_hours": entry(gpu_h, fmt(gpu_h, 2), BILLING),
            "usd": entry(usd, fmt(usd, 2), BILLING),
            "billed_usd": entry(0, "0", f"{BILLING} (label: {label})"),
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
