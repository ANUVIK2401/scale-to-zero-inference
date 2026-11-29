"""Summarize measured warm and cold job latency and worker capacity."""

import argparse
import csv
import json
from collections.abc import Sequence
from itertools import pairwise
from pathlib import Path

PHASES = ("warm", "cold")
JOB_FIELDS = ("job_id", "phase", "status", "enqueued_at", "first_token_at", "finished_at")
METRIC_FIELDS = ("observed_at_ms", "ready", "worker_nodes")
LatencySummary = dict[str, float | int | None]


def read_csv(path: Path, required: Sequence[str]) -> list[dict[str, str]]:
    with path.open(newline="") as stream:
        records = csv.DictReader(stream)
        fields = records.fieldnames or []
        if len(set(fields)) != len(fields) or any(field not in fields for field in required):
            raise ValueError(f"Invalid CSV fields in {path}")
        rows = list(records)
    if any(None in row or any(value is None for value in row.values()) for row in rows):
        raise ValueError(f"Invalid CSV row in {path}")
    return rows


def nonnegative(value: str, field: str) -> int:
    try:
        count = int(value)
    except ValueError as error:
        raise ValueError(f"{field} must be an integer, got {value!r}") from error
    if count < 0:
        raise ValueError(f"{field} must be nonnegative")
    return count


def duration_ms(row: dict[str, str], end_field: str) -> int | None:
    start, end = row["enqueued_at"], row[end_field]
    if not start or not end:
        return None
    duration = nonnegative(end, end_field) - nonnegative(start, "enqueued_at")
    if duration < 0:
        raise ValueError(f"{end_field} precedes enqueue for job {row['job_id']}")
    return duration


def percentile(sorted_samples: Sequence[int], fraction: float) -> float | None:
    if not sorted_samples:
        return None
    rank = (len(sorted_samples) - 1) * fraction
    lower = int(rank)
    upper = min(lower + 1, len(sorted_samples) - 1)
    return sorted_samples[lower] + (sorted_samples[upper] - sorted_samples[lower]) * (rank - lower)


def summarize_phase(rows: Sequence[dict[str, str]]) -> LatencySummary:
    completed = [row for row in rows if row["status"] == "done"]
    result: LatencySummary = {"jobs": len(rows), "done": len(completed)}
    for name, field in (("latency", "finished_at"), ("ttft", "first_token_at")):
        durations = sorted(value for row in completed if (value := duration_ms(row, field)) is not None)
        result.update({f"{name}_samples": len(durations), f"{name}_p50_ms": percentile(durations, 0.5),
                       f"{name}_p95_ms": percentile(durations, 0.95)})
    return result


def summarize_jobs(rows: Sequence[dict[str, str]]) -> dict[str, LatencySummary]:
    by_phase: dict[str, list[dict[str, str]]] = {phase: [] for phase in PHASES}
    seen: set[str] = set()
    for row in rows:
        job_id, phase = row["job_id"], row["phase"]
        if not job_id or phase not in by_phase or not row["status"]:
            raise ValueError(f"Invalid job ID, phase or status in {row!r}")
        if job_id in seen:
            raise ValueError(f"Duplicate job ID {job_id}")
        seen.add(job_id)
        by_phase[phase].append(row)
    return {phase: summarize_phase(jobs) for phase, jobs in by_phase.items()}


def summarize_capacity(rows: Sequence[dict[str, str]]) -> dict[str, int | float | None]:
    samples = [tuple(nonnegative(row[field], field) for field in METRIC_FIELDS) for row in rows]
    if len(samples) < 2:
        return {"metric_samples": len(samples), "replica_seconds": None, "node_seconds": None}
    replica_ms = node_ms = 0
    for (start, ready, nodes), (end, _, _) in pairwise(samples):
        elapsed = end - start
        if elapsed <= 0:
            raise ValueError("Metric timestamps must be strictly increasing")
        replica_ms += elapsed * ready
        node_ms += elapsed * nodes
    return {"metric_samples": len(samples), "replica_seconds": replica_ms / 1000,
            "node_seconds": node_ms / 1000}


def display(value: int | float | None) -> str:
    return "n/a" if value is None else f"{value:g}"


def markdown(jobs: dict[str, LatencySummary], capacity: dict[str, int | float | None]) -> str:
    lines = [
        "# Burst latency and worker capacity",
        "",
        "| Phase | Jobs | Done | Latency samples | Latency p50 (ms) | Latency p95 (ms) | TTFT samples | TTFT p50 (ms) | TTFT p95 (ms) |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    fields = ("jobs", "done", "latency_samples", "latency_p50_ms", "latency_p95_ms",
              "ttft_samples", "ttft_p50_ms", "ttft_p95_ms")
    for phase in PHASES:
        cells = " | ".join(display(jobs[phase][field]) for field in fields)
        lines.append(f"| {phase} | {cells} |")
    lines.extend([
        "",
        f"Ready workers used {display(capacity['replica_seconds'])} replica-seconds.",
        f"The worker pool used {display(capacity['node_seconds'])} node-seconds.",
        "",
        "Latencies use Redis job timestamps. The capacity totals hold each sampled count "
        "until the next timestamp and cover the recorded observation interval.",
        "",
        "Source files are `jobs.csv` and `metrics.csv` in this run.",
        "",
    ])
    return "\n".join(lines)


def write_reports(run: Path, json_body: str, md_body: str) -> None:
    created: list[Path] = []
    try:
        for name, content in (("summary.json", json_body), ("summary.md", md_body)):
            path = run / name
            with path.open("x") as output:
                created.append(path)
                output.write(content)
    except OSError:
        for path in created:
            path.unlink(missing_ok=True)
        raise


def analyze_run(run: Path) -> dict[str, object]:
    jobs = summarize_jobs(read_csv(run / "jobs.csv", JOB_FIELDS))
    capacity = summarize_capacity(read_csv(run / "metrics.csv", METRIC_FIELDS))
    result: dict[str, object] = {**jobs, **capacity}
    write_reports(run, json.dumps(result, indent=2, sort_keys=True) + "\n", markdown(jobs, capacity))
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path, help="burst-idle-burst results directory")
    args = parser.parse_args()
    try:
        summary = analyze_run(args.run)
    except (OSError, ValueError) as error:
        parser.exit(1, f"Analysis failed: {error}\n")
    print(json.dumps(summary))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
