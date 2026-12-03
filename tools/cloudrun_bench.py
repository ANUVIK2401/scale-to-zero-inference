"""Cloud Run L4 GPU experiments: cold start (E1/E2/E6), burst-idle-burst (E5), revision
replacement under load (E3), throughput (E7) and billable instance time (E4).

The Rust gateway, Redis and worker run on the Mac through docker compose; the worker calls
vLLM on Cloud Run with an identity token that this script writes and refreshes.
"""

import argparse
import json
import math
import os
import random
import subprocess
import threading
import time
from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path

import requests

from load_test import TIMINGS, collect_jobs, git_sha, local_session, new_run, submit_jobs, write_json, write_rows

PROJECT = "project-906be6f7-8479-464b-a26"
REGION = "europe-west1"
# One lane = one Cloud Run service + one local compose stack, so experiments can run in parallel.
SERVICE = os.environ.get("S2Z_SERVICE", "s2z-vllm")
LANE = int(os.environ.get("S2Z_LANE", "0"))
GATEWAY = f"http://127.0.0.1:{8080 + LANE}"
ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / "results" / "cloudrun-gpu"
COMPOSE = ["docker", "compose", "-f", str(ROOT / "docker-compose.yml"), "-f", str(ROOT / "docker-compose.cloudrun.yml"),
           *(["-p", f"s2z-lane{LANE}"] if LANE else [])]
TOKEN_REFRESH_S = 60  # gcloud reuses its cached identity token until expiry, so poll often
VLLM_IMAGE = "docker.io/vllm/vllm-openai:v0.10.2"
VLLM_VERSION = "0.10.2"
BUCKET = f"s2z-weights-{PROJECT[-12:]}"
AR_REPO = f"{REGION}-docker.pkg.dev/{PROJECT}/s2z-cloudrun"
# Hugging Face ids; the served name is what the worker sends as `model`.
MODELS = {
    "qwen2.5-0.5b": "Qwen/Qwen2.5-0.5B-Instruct",
    "qwen2.5-1.5b": "Qwen/Qwen2.5-1.5B-Instruct",
    "qwen2.5-7b-awq": "Qwen/Qwen2.5-7B-Instruct-AWQ",
}
RESOURCES = ["--gpu=1", "--gpu-type=nvidia-l4", "--no-gpu-zonal-redundancy", "--cpu=8", "--memory=32Gi",
             "--no-cpu-throttling", "--min-instances=0", "--max-instances=1", "--concurrency=64",
             "--timeout=900", "--no-allow-unauthenticated", "--port=8000"]
# Cloud Run may start the instance on the switch back to auto, a few hundred ms before the job's
# request lands; a trial is valid when the serving instance started within this window of enqueue.
START_SLACK_MS = 2000
PROBE = "httpGet.path=/health,httpGet.port=8000,initialDelaySeconds=0,periodSeconds=2,failureThreshold=450,timeoutSeconds=2"
Row = dict[str, object]


def sh(*args: str, timeout: float = 1800) -> str:
    return subprocess.run(args, check=True, capture_output=True, text=True, timeout=timeout).stdout


def gcloud(*args: str, timeout: float = 1800) -> str:
    return sh("gcloud", *args, f"--project={PROJECT}", "--quiet", timeout=timeout)


def model_source(variant: str, model: str) -> str:
    """Where vLLM loads weights from for this variant."""
    name = MODELS[model].split("/")[1]
    return {"hf": MODELS[model], "gcs": f"/weights/{name}", "baked": f"/models/{name}"}[variant]


def deploy_args(variant: str, model: str, eager: bool) -> list[str]:
    image = f"{AR_REPO}/s2z-vllm-{model}:v{VLLM_VERSION}" if variant == "baked" else VLLM_IMAGE
    vargs = [f"--model={model_source(variant, model)}", "--dtype=float16" if "awq" not in model else "--dtype=auto",
             "--max-model-len=4096", f"--served-model-name={model}"]
    if eager:
        vargs.append("--enforce-eager")
    out = [f"--image={image}", *RESOURCES, f"--startup-probe={PROBE}", f"--args={','.join(vargs)}",
           "--clear-volumes", "--clear-volume-mounts"]
    if variant == "gcs":
        # vLLM's mmap loader makes range reads. Keep its cache local to each cold instance.
        cache = "cache-dir=cr-volume:weights-cache;file-cache-max-size-mb=4096;file-cache-cache-file-for-range-read=true"
        out += ["--add-volume=name=weights-cache,type=in-memory,size-limit=4Gi",
                "--add-volume-mount=volume=weights-cache,mount-path=/mnt/weights-cache",
                f"--add-volume=name=weights,type=cloud-storage,bucket={BUCKET},readonly=true,mount-options={cache}",
                "--add-volume-mount=volume=weights,mount-path=/weights"]
    return out


def deploy(variant: str, model: str, eager: bool, suffix: str, health_check: bool = False) -> dict[str, object]:
    """Deploy a new revision that takes all traffic. Without the deploy health check it has 0 instances."""
    started = time.time()
    gcloud("run", "deploy", SERVICE, f"--region={REGION}", f"--revision-suffix={suffix}",
           "--deploy-health-check" if health_check else "--no-deploy-health-check", "--scaling=auto",
           *deploy_args(variant, model, eager))
    revision = f"{SERVICE}-{suffix}"
    desc = json.loads(gcloud("run", "revisions", "describe", revision, f"--region={REGION}", "--format=json"))
    return {"revision": revision, "deploy_started_ms": int(started * 1000), "deploy_done_ms": int(time.time() * 1000),
            "image": desc["spec"]["containers"][0]["image"], "image_digest": desc.get("status", {}).get("imageDigest"),
            "args": desc["spec"]["containers"][0].get("args", []),
            "volumes": desc["spec"].get("volumes", [])}


def to_zero() -> tuple[int, int]:
    """Stop every instance (manual scaling 0), then return to autoscaling (min 0).

    Returns (zero_ms, auto_ms). Submit right after: about 28 s after the switch to auto,
    Cloud Run may start one instance on its own. A new revision alone is not enough either:
    rollout pre-starts instances to match the old revision.
    """
    gcloud("run", "services", "update", SERVICE, f"--region={REGION}", "--scaling=0")
    zero_ms = int(time.time() * 1000)
    time.sleep(15)
    gcloud("run", "services", "update", SERVICE, f"--region={REGION}", "--scaling=auto")  # service-level only: no new revision
    return zero_ms, int(time.time() * 1000)


def service_url() -> str:
    return gcloud("run", "services", "describe", SERVICE, f"--region={REGION}", "--format=value(status.url)").strip()


class TokenFile:
    """Writes an identity token for the worker and refreshes it in the background."""

    def __init__(self, directory: Path) -> None:
        directory.mkdir(parents=True, exist_ok=True)
        self.path = directory / "token"
        self.stop = threading.Event()
        self.refresh()
        threading.Thread(target=self.loop, daemon=True).start()

    def refresh(self) -> None:
        token = sh("gcloud", "auth", "print-identity-token").strip()
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(token)
        tmp.replace(self.path)

    def loop(self) -> None:
        while not self.stop.wait(TOKEN_REFRESH_S):
            try:
                self.refresh()
            except subprocess.SubprocessError as error:  # keep the old token; it is still valid for 30 min
                print(f"token refresh failed: {error}", flush=True)

    def header(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.path.read_text().strip()}"}


def lane_ports() -> dict[str, str]:
    return {"GATEWAY_PORT": str(8080 + LANE), "WORKER_METRICS_PORT": str(9090 + LANE)}


def compose_env(url: str, token_dir: Path) -> dict[str, str]:
    return {**os.environ, "COMPOSE_DISABLE_ENV_FILE": "1", "BACKEND_URL": url,
            "TOKEN_DIR": str(token_dir), **lane_ports()}


def reset_stack(url: str, token_dir: Path, model: str) -> None:
    """Fresh Redis and worker: a job left by an aborted run would keep waking the backend."""
    subprocess.run([*COMPOSE, "down", "-v"], check=True, env=compose_env(url, token_dir),
                   capture_output=True, text=True)
    worker_up(url, token_dir, model, 4)


def worker_up(url: str, token_dir: Path, model: str, concurrency: int) -> None:
    env = {**compose_env(url, token_dir), "MODEL": model,
           "WORKER_CONCURRENCY": str(concurrency), "WORKER_PREFETCH": str(concurrency)}
    subprocess.run([*COMPOSE, "up", "-d", "--force-recreate", "--no-build", "redis", "gateway", "worker"],
                   check=True, env=env, capture_output=True, text=True)


def worker_logs(token_dir: Path) -> str:
    logs = subprocess.run([*COMPOSE, "logs", "--no-color", "worker"],
                          env=compose_env("x", token_dir), capture_output=True, text=True)
    return logs.stdout + logs.stderr


def read_logs(revision: str, since_ms: int) -> list[dict[str, object]]:
    since = datetime.fromtimestamp(since_ms / 1000, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    flt = (f'resource.type="cloud_run_revision" AND resource.labels.service_name="{SERVICE}" '
           f'AND resource.labels.revision_name="{revision}" AND timestamp>="{since}"')
    return json.loads(gcloud("logging", "read", flt, "--format=json", "--order=asc", "--limit=5000"))


def log_ms(entry: dict[str, object]) -> int:
    stamp = str(entry["timestamp"]).replace("Z", "+00:00")
    if "." in stamp:  # Python wants at most 6 fractional digits
        head, rest = stamp.split(".", 1)
        frac, tz = rest[:rest.index("+")], rest[rest.index("+"):]
        stamp = f"{head}.{frac[:6]}{tz}"
    return int(datetime.fromisoformat(stamp).timestamp() * 1000)


def log_text(entry: dict[str, object]) -> str:
    payload = entry.get("textPayload") or entry.get("jsonPayload") or ""
    return payload if isinstance(payload, str) else json.dumps(payload)


def log_phases(entries: Sequence[dict[str, object]]) -> dict[str, int | None]:
    """Instance start, container start and vLLM ready from Cloud Run logs (epoch ms)."""
    def first(pred: Callable[[dict[str, object]], bool]) -> int | None:
        stamps = [log_ms(e) for e in entries if pred(e)]
        return min(stamps) if stamps else None

    def system(e: dict[str, object]) -> bool:
        return str(e.get("logName", "")).endswith("varlog%2Fsystem")

    start = first(lambda e: system(e) and "Starting new instance" in log_text(e))
    after = start or 0  # ignore output from the previous instance shutting down

    def later(pred: Callable[[dict[str, object]], bool]) -> int | None:
        return first(lambda e: log_ms(e) >= after and pred(e))

    return {
        "instance_start_ms": start,
        "container_start_ms": later(lambda e: str(e.get("logName", "")).endswith(("stdout", "stderr"))),
        "vllm_ready_ms": later(lambda e: "Application startup complete" in log_text(e)),
        "probe_ok_ms": later(lambda e: system(e) and "probe succeeded" in log_text(e).lower()),
    }


def instance_starts(entries: Sequence[dict[str, object]]) -> int:
    return sum("Starting new instance" in log_text(e) for e in entries)


def percentile(values: Sequence[float], q: float) -> float | None:
    """Nearest-rank percentile."""
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(0, math.ceil(q / 100 * len(ordered)) - 1)]


def latencies(rows: Sequence[Row]) -> list[int]:
    return [int(r["finished_at"]) - int(r["created_at"]) for r in rows
            if r.get("status") == "done" and r.get("finished_at") and r.get("created_at")]


def billable_seconds(start_ms: int, end_ms: int, token: str) -> float:
    """Sum of run.googleapis.com/container/billable_instance_time for the service in the window."""
    fmt = "%Y-%m-%dT%H:%M:%SZ"
    params = {
        "filter": f'metric.type="run.googleapis.com/container/billable_instance_time" '
                  f'AND resource.labels.service_name="{SERVICE}"',
        "interval.startTime": datetime.fromtimestamp(start_ms / 1000, UTC).strftime(fmt),
        "interval.endTime": datetime.fromtimestamp(end_ms / 1000, UTC).strftime(fmt),
    }
    url = f"https://monitoring.googleapis.com/v3/projects/{PROJECT}/timeSeries"
    total, page = 0.0, None
    while True:
        response = requests.get(url, params={**params, **({"pageToken": page} if page else {})},
                                headers={"Authorization": f"Bearer {token}"}, timeout=30)
        response.raise_for_status()
        body = response.json()
        for series in body.get("timeSeries", []):
            for point in series["points"]:
                total += float(point["value"].get("doubleValue", point["value"].get("int64Value", 0)))
        page = body.get("nextPageToken")
        if not page:
            return total


def settings(args: argparse.Namespace, extra: dict[str, object]) -> dict[str, object]:
    return {"git_sha": git_sha(), "env": "cloudrun", "region": REGION, "gpu": "nvidia-l4 x1 (no zonal redundancy)",
            "resources": RESOURCES, "service": SERVICE, "vllm_version": VLLM_VERSION, "seed": args.seed,
            "variant": args.variant, "model": args.model, "hf_model": MODELS[args.model], "eager": args.eager,
            "started_at": datetime.now(UTC).isoformat(), **extra}


def one_job(session: requests.Session, run_tag: str, seed: int, max_tokens: int, timeout: float) -> Row:
    ids = submit_jobs(session, GATEWAY, 1, seed, run_tag, max_tokens)
    return collect_jobs(session, GATEWAY, ids, timeout)[0]


def suffix(tag: str) -> str:
    return f"{tag}-{datetime.now(UTC):%m%d%H%M%S}"


def cmd_cold(args: argparse.Namespace, tokens: TokenFile) -> Path:
    """Cold starts until args.runs valid trials (at most args.runs + 3 attempts).

    Each trial: manual scaling 0 (no instances), back to auto, submit 1 job immediately.
    """
    run = new_run(RESULTS / args.experiment)
    session, trials = local_session(), []
    url = service_url()
    rev = deploy(args.variant, args.model, args.eager, suffix(args.experiment), health_check=True)
    # Warm-up job: the worker must be past its startup /health wait before we scale to zero,
    # otherwise its health poll, not the job, starts the instance.
    one_job(session, f"{run.name}-warmup", args.seed, 8, args.timeout)
    i = 0
    while sum(bool(phase_row(t)["valid"]) for t in trials) < args.runs and i < args.runs + 3:
        zero_ms, auto_ms = to_zero()
        job = one_job(session, f"{run.name}-{i}", args.seed + i, args.max_tokens, args.trial_timeout)
        time.sleep(90)  # let logs land
        entries = read_logs(str(rev["revision"]), zero_ms)
        (run / f"trial-{i}-logs.json").write_text(json.dumps(entries))
        before = sum(log_ms(e) < auto_ms - START_SLACK_MS for e in entries if "Starting new instance" in log_text(e))
        trials.append({"trial": i, **rev, "zero_at_ms": zero_ms, "auto_at_ms": auto_ms, "instances_before_job": before,
                       **{k: job.get(k) for k in ("job_id", "status", "attempts", *TIMINGS)}, **log_phases(entries)})
        print(json.dumps(phase_row(trials[-1])), flush=True)
        if job.get("status") != "done":  # clear the pending job so it cannot wake the next trial
            (run / f"trial-{i}-worker.log").write_text(worker_logs(tokens.path.parent))
            reset_stack(url, tokens.path.parent, args.model)
            one_job(session, f"{run.name}-rewarm{i}", args.seed, 8, args.timeout)
        i += 1
    write_rows(run / "trials.csv", trials, list(trials[0]))
    write_rows(run / "phases.csv", [phase_row(t) for t in trials], list(phase_row(trials[0])))
    write_json(run / "settings.json", settings(args, {"experiment": args.experiment, "target_valid_runs": args.runs,
                                                       "image_digest": rev["image_digest"], "vllm_args": rev["args"],
                                                       "max_tokens": args.max_tokens,
                                                       "volumes": rev["volumes"],
                                                       "trial_timeout_s": args.trial_timeout,
                                                       "protocol": "scaling=0 then scaling=auto, submit immediately; "
                                                                   "valid if the job completed with a first token "
                                                                   "and no instance was present before the switch, "
                                                                   f"with serving instance start within "
                                                                   f"{START_SLACK_MS} ms of enqueue"}))
    return run


def phase_row(t: Row) -> Row:
    """Durations in ms from job enqueue. Mac clock (Redis) vs Google clock (logs); both NTP-synced."""
    base = t.get("enqueued_at")

    def rel(key: str) -> int | None:
        v = t.get(key)
        return int(v) - int(base) if v is not None and base is not None else None

    start, enq = t.get("instance_start_ms"), t.get("enqueued_at")
    return {"trial": t["trial"], "revision": t["revision"], "status": t["status"],
            "instances_before_job": t["instances_before_job"],
            "valid": t["status"] == "done" and t.get("first_token_at") is not None
            and t["instances_before_job"] == 0 and start is not None and enq is not None
            and abs(int(start) - int(enq)) <= START_SLACK_MS,
            "start_to_first_token": (int(t["first_token_at"]) - int(start)) if start and t.get("first_token_at") else None, "instance_start": rel("instance_start_ms"),
            "container_start": rel("container_start_ms"), "vllm_ready": rel("vllm_ready_ms"),
            "first_token": rel("first_token_at"), "done": rel("finished_at")}


def burst(session: requests.Session, run: Path, name: str, count: int, seed: int, max_tokens: int,
          timeout: float) -> list[Row]:
    ids = submit_jobs(session, GATEWAY, count, seed, f"{run.name}-{name}", max_tokens)
    rows = collect_jobs(session, GATEWAY, ids, timeout)
    write_rows(run / f"{name}.csv", rows)
    return rows


def stats(rows: Sequence[Row]) -> dict[str, object]:
    lat = latencies(rows)
    return {"jobs": len(rows), "done": sum(r["status"] == "done" for r in rows),
            "p50_ms": percentile(lat, 50), "p95_ms": percentile(lat, 95)}


def cmd_e5(args: argparse.Namespace, tokens: TokenFile) -> Path:
    """Burst-idle-burst, same shape and seed as GKE E5 (50 jobs, 32 tokens, 600 s idle)."""
    run = new_run(RESULTS / (args.experiment if args.experiment.startswith("e5") else "e5"))
    session = local_session()
    rev = deploy(args.variant, args.model, args.eager, suffix("e5"), health_check=True)
    one_job(session, f"{run.name}-warmup", args.seed, 8, args.timeout)
    zero_ms, _ = to_zero()
    t0 = int(time.time() * 1000)
    first = burst(session, run, "burst1", args.burst, args.seed, args.max_tokens, args.timeout)
    t1 = int(time.time() * 1000)
    time.sleep(args.idle)
    second = burst(session, run, "burst2", args.burst, args.seed + 1, args.max_tokens, args.timeout)
    t2 = int(time.time() * 1000)
    time.sleep(90)
    entries = read_logs(str(rev["revision"]), zero_ms)
    (run / "logs.json").write_text(json.dumps(entries))
    starts = sorted(log_ms(e) for e in entries if "Starting new instance" in log_text(e))
    summary = {"burst1": stats(first), "burst2": stats(second), "window_start_ms": t0, "burst1_end_ms": t1,
               "window_end_ms": t2, "zero_at_ms": zero_ms, "instance_start_times_ms": starts,
               "burst2_cold": any(t1 + int(args.idle * 1000) - 5000 <= s <= t2 for s in starts), **rev}
    write_json(run / "summary.json", summary)
    write_json(run / "settings.json", settings(args, {"experiment": run.parent.name, "burst": args.burst, "idle_seconds": args.idle,
                                                       "max_tokens": args.max_tokens, "image_digest": rev["image_digest"],
                                                       "vllm_args": rev["args"]}))
    print(json.dumps({k: summary[k] for k in ("burst1", "burst2", "burst2_cold")}), flush=True)
    return run


def cmd_e3(args: argparse.Namespace, tokens: TokenFile) -> Path:
    """200-job burst; deploy a new revision twice mid-burst; count accepted, lost, done, duplicates."""
    run = new_run(RESULTS / "e3")
    session = local_session()
    deploy(args.variant, args.model, args.eager, suffix("e3w"), health_check=True)  # warm start point
    ids = submit_jobs(session, GATEWAY, args.burst, args.seed, run.name, args.max_tokens)
    replaced: list[Row] = []

    def observe(rows: list[Row]) -> None:
        done = sum(r["status"] == "done" for r in rows)
        for threshold in (args.burst // 4, args.burst // 2):
            if done >= threshold and len(replaced) < (1 if threshold == args.burst // 4 else 2):
                replaced.append({"at_done": done, **deploy(args.variant, args.model, args.eager,
                                                           suffix(f"e3r{len(replaced)}"), health_check=True)})

    rows = collect_jobs(session, GATEWAY, ids, args.timeout, observe=observe)
    write_rows(run / "jobs.csv", rows)
    write_rows(run / "replacements.csv", replaced, list(replaced[0]) if replaced else ["at_done"])
    counts = {s: sum(r["status"] == s for r in rows) for s in ("done", "failed", "dead", "lost")}
    counts["unresolved"] = len(rows) - sum(counts.values())  # queued or running when collection stopped
    summary = {"accepted": len(ids), "unique_ids": len(set(ids)), **counts,
               "redelivered": sum(int(r.get("attempts") or 0) > 1 for r in rows), "replacements": len(replaced)}
    write_json(run / "summary.json", summary)
    write_json(run / "settings.json", settings(args, {"experiment": "e3", "burst": args.burst, "max_tokens": args.max_tokens}))
    print(json.dumps(summary), flush=True)
    return run


def vllm_tokens(url: str, tokens: TokenFile) -> float:
    text = requests.get(f"{url}/metrics", headers=tokens.header(), timeout=60).text
    return sum(float(line.split()[-1]) for line in text.splitlines()
               if line.startswith("vllm:generation_tokens_total"))


def cmd_e7(args: argparse.Namespace, tokens: TokenFile) -> Path:
    """Throughput and latency at several worker concurrencies on one warm L4."""
    run = new_run(RESULTS / "e7")
    session, url, out = local_session(), service_url(), []
    rev = deploy(args.variant, args.model, args.eager, suffix("e7"), health_check=True)
    for c in args.concurrency:
        worker_up(url, tokens.path.parent, args.model, c)
        time.sleep(15)
        one_job(session, f"{run.name}-warm{c}", args.seed, 8, args.timeout)
        jobs = max(32, 4 * c)
        before = vllm_tokens(url, tokens)
        rows = burst(session, run, f"c{c}", jobs, args.seed, args.max_tokens, args.timeout)
        generated = vllm_tokens(url, tokens) - before
        done = [r for r in rows if r["status"] == "done"]
        wall = (max(int(r["finished_at"]) for r in done) - min(int(r["created_at"]) for r in done)) / 1000
        out.append({"concurrency": c, "jobs": jobs, **stats(rows), "generated_tokens": generated,
                    "wall_s": wall, "tokens_per_s": round(generated / wall, 1)})
        print(json.dumps(out[-1]), flush=True)
    write_rows(run / "throughput.csv", out, list(out[0]))
    write_json(run / "settings.json", settings(args, {"experiment": "e7", "max_tokens": args.max_tokens,
                                                       "image_digest": rev["image_digest"], "vllm_args": rev["args"]}))
    worker_up(url, tokens.path.parent, args.model, 4)
    return run


def cmd_billing(args: argparse.Namespace, tokens: TokenFile) -> Path | None:
    token = sh("gcloud", "auth", "print-access-token").strip()
    end_ms = args.end_ms or int(time.time() * 1000)
    secs = billable_seconds(args.start_ms, end_ms, token)
    wall = (end_ms - args.start_ms) / 1000
    # E4: computed from list prices, not read from a bill. 8 vCPU + 32 GiB + 1 L4, prices fetched 2026-12-02.
    per_s = 0.0001867 + 8 * 0.000018 + 32 * 0.000002
    out = {"start_ms": args.start_ms, "end_ms": end_ms, "wall_seconds": wall, "billable_instance_seconds": secs,
           "gpu_hours": round(secs / 3600, 3), "usd_per_instance_second": per_s,
           "computed_usd_scale_to_zero": round(secs * per_s, 2), "computed_usd_always_on": round(wall * per_s, 2),
           "label": "computed, not billed"}
    run = new_run(RESULTS / "e4")
    write_json(run / "billing.json", out)
    write_json(run / "settings.json", settings(args, {"experiment": "e4"}))
    print(json.dumps(out), flush=True)
    return None


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("command", choices=("cold", "e5", "e3", "e7", "billing", "worker"))
    p.add_argument("--experiment", default="e1")
    p.add_argument("--variant", choices=("hf", "gcs", "baked"), default="hf")
    p.add_argument("--model", choices=tuple(MODELS), default="qwen2.5-1.5b")
    p.add_argument("--eager", action="store_true")
    p.add_argument("--runs", type=int, default=5)
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--max-tokens", type=int, default=32)
    p.add_argument("--burst", type=int, default=50)
    p.add_argument("--idle", type=float, default=600)
    p.add_argument("--timeout", type=float, default=1200)
    p.add_argument("--trial-timeout", type=float, default=420)
    p.add_argument("--concurrency", type=int, nargs="+", default=[1, 4, 16, 32])
    p.add_argument("--start-ms", type=int)
    p.add_argument("--end-ms", type=int)
    p.add_argument("--token-dir", type=Path, default=Path(os.environ.get("TMPDIR", "/tmp")) / "s2z-token")
    args = p.parse_args()
    random.seed(args.seed)
    tokens = TokenFile(args.token_dir)
    if args.command == "worker":
        worker_up(service_url(), args.token_dir, args.model, 4)
        return 0
    if args.command != "billing":
        reset_stack(service_url(), args.token_dir, args.model)
    started = int(time.time() * 1000)
    run = {"cold": cmd_cold, "e5": cmd_e5, "e3": cmd_e3, "e7": cmd_e7, "billing": cmd_billing}[args.command](args, tokens)
    if run is not None:
        (run / "worker.log").write_text(worker_logs(args.token_dir))
        time.sleep(120)  # monitoring lag
        token = sh("gcloud", "auth", "print-access-token").strip()
        secs = billable_seconds(started - 60_000, int(time.time() * 1000), token)
        write_json(run / "billable.json", {"window_start_ms": started - 60_000, "window_end_ms": int(time.time() * 1000),
                                           "billable_instance_seconds": secs,
                                           "metric": "run.googleapis.com/container/billable_instance_time"})
        print(f"RUN {run.relative_to(ROOT)} billable_s={secs:.0f}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
