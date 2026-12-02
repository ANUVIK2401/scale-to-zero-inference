#!/usr/bin/env python3
"""Run two reproducible bursts through the CARC gateway and save per-job results."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
from dataclasses import dataclass
import json
from pathlib import Path
import random
import re
import time
import urllib.error
import urllib.request


TERMINAL = {"done", "failed", "dead", "lost"}
TIMINGS = ("created_at", "enqueued_at", "claimed_at", "first_token_at", "finished_at")


@dataclass(frozen=True)
class Submission:
    phase: str
    index: int
    job_id: str


def phase_counts(total):
    return (total + 1) // 2, total // 2


def payloads(total, seed):
    rng = random.Random(seed)
    return tuple({"messages": [{"role": "user", "content":
                                f"Name two facts about the number {rng.randint(10, 100000)}. /no_think"}],
                  "temperature": 0, "max_tokens": 32} for _ in range(total))


def request_json(request):
    with urllib.request.urlopen(request, timeout=5) as response:
        return json.load(response)


def submit(url, phase, index, seed, payload):
    request = urllib.request.Request(
        url + "/v1/jobs", json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", "Idempotency-Key": f"w3-{seed}-{phase}-{index}"},
    )
    job_id = request_json(request)["job_id"]
    if not re.fullmatch(r"[a-zA-Z0-9-]{1,64}", job_id):
        raise ValueError(f"Invalid job id for {phase} request {index}: {job_id!r}")
    return Submission(phase, index, job_id)


def unique_jobs(jobs):
    if len({job.job_id for job in jobs}) != len(jobs):
        raise ValueError("Gateway returned duplicate job IDs")


def get_job(url, job):
    try:
        result = request_json(url + "/v1/jobs/" + job.job_id)
    except urllib.error.HTTPError as error:
        if error.code != 404:
            raise
        return {"job_id": job.job_id, "status": "lost"}
    if result["job_id"] != job.job_id or result["status"] not in TERMINAL | {"queued", "running"}:
        raise ValueError(f"Unexpected gateway status for {job.job_id}: {result!r}")
    return result


def wait_jobs(pool, url, jobs, *, clock=time.monotonic, sleep=time.sleep):
    pending = tuple(jobs)
    deadline = clock() + 900
    while pending and clock() < deadline:
        states = tuple(pool.map(lambda job: get_job(url, job), pending))
        for job, state in zip(pending, states):
            if state["status"] in TERMINAL:
                yield job, state
        pending = tuple(job for job, state in zip(pending, states) if state["status"] not in TERMINAL)
        if pending:
            sleep(0.5)
    for job in pending:
        yield job, {"job_id": job.job_id, "status": "timeout"}


def backend_ready(url):
    try:
        with urllib.request.urlopen(url, timeout=1) as response:
            return response.status == 200
    except (urllib.error.URLError, TimeoutError):
        return False


def run_bursts(args):
    cold, _ = phase_counts(args.burst)
    inputs = payloads(args.burst, args.seed)
    phases = (("cold", inputs[:cold]), ("warm", inputs[cold:]))
    all_jobs = ()
    outcomes = []
    with (ThreadPoolExecutor(max_workers=12) as pool,
          (args.out / "submissions.jsonl").open("w", buffering=1) as submissions,
          (args.out / "responses.jsonl").open("w", buffering=1) as responses,
          (args.out / "jobs.csv").open("w", newline="", buffering=1) as jobs_file,
          (args.out / "phases.csv").open("w", newline="", buffering=1) as phases_file):
        jobs_csv = csv.writer(jobs_file)
        phases_csv = csv.writer(phases_file)
        jobs_csv.writerow(("phase", "index", "job_id", "status", "attempts", *TIMINGS))
        phases_csv.writerow(("phase", "requests", "started_at_ms", "finished_at_ms", "backend_ready_at_start"))
        for phase, batch in phases:
            ready = backend_ready(args.backend_health)
            started = time.time_ns() // 1_000_000
            jobs = []
            for job in pool.map(lambda item: submit(args.url, phase, item[0], args.seed, item[1]),
                                enumerate(batch)):
                submissions.write(json.dumps(vars(job)) + "\n")
                jobs.append(job)
            all_jobs = (*all_jobs, *jobs)
            unique_jobs(all_jobs)
            for job, state in wait_jobs(pool, args.url, jobs):
                responses.write(json.dumps({"phase": phase, "index": job.index, "job": state}) + "\n")
                timings = state.get("timings", {})
                jobs_csv.writerow((phase, job.index, job.job_id, state["status"], state.get("attempts"),
                                   *(timings.get(key) for key in TIMINGS)))
                outcomes.append(state["status"])
            phases_csv.writerow((phase, len(batch), started, time.time_ns() // 1_000_000, ready))
            if phase == "cold":
                time.sleep(args.idle_seconds)
    return {status: outcomes.count(status) for status in sorted(set(outcomes))}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8080")
    parser.add_argument("--backend-health", default="http://127.0.0.1:8000/health")
    parser.add_argument("--burst", type=int, default=200, help="total requests across both bursts")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--idle-seconds", type=float, default=10)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    if not 2 <= args.burst <= 200 or not 0 <= args.idle_seconds <= 60:
        parser.error("--burst must be 2..200 and --idle-seconds must be 0..60")
    if args.dry_run:
        print(f"Submit {phase_counts(args.burst)} requests with seed {args.seed}; save job states and timings")
        return
    if args.out is None:
        parser.error("--out is required")
    outcomes = run_bursts(args)
    (args.out / "load_summary.json").write_text(json.dumps({"seed": args.seed, "requested": args.burst,
                                                          "outcomes": outcomes}, indent=2) + "\n")
    if outcomes.get("done") != args.burst:
        parser.exit(1, f"Unsuccessful gateway jobs: {outcomes}\n")


if __name__ == "__main__":
    main()
