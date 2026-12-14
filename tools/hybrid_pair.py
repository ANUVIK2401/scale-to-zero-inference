"""Local Redis and Rust processes driving a paired L4 trial from hybrid_run."""

import json
import os
import re
import subprocess
import sys
import tempfile
import time
from contextlib import ExitStack
from pathlib import Path
from urllib.parse import urlsplit

import redis
import requests

from cloudrun_bench import ROOT, TokenFile, write_json, gcloud, REGION
from hybrid_run import LANES, MODEL
from hybrid_trace import run_trace

PORT = 16583
DURATION = 1440
LIVE = "http://127.0.0.1:18380"
CONTROL = "http://127.0.0.1:18381"


def database(lane):
    return f"redis://127.0.0.1:{PORT}/{LANES.index(lane)+1}"


def window(now):
    start = (int(now + 5) // 60 + 1) * 60
    return start, start + DURATION


def stop(proc):
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=7)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


def launch(stack, root, name, cmd, **env):
    log = stack.enter_context((root / f"{name}.log").open("w"))
    proc = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, env={**os.environ, **env})
    stack.callback(stop, proc)
    time.sleep(0.15)
    if proc.poll() is not None:
        raise RuntimeError(f"{name} startup failed. See {log.name}")
    return proc


def worker(stack, root, services, tokens, lane, packed=False):
    url = services[lane]["url"]
    parsed = urlsplit(url)
    if parsed.scheme != "https" or not parsed.netloc.endswith(".run.app") or parsed.username:
        raise ValueError("Expected private Cloud Run URL")
    size = "32" if packed and lane != "chat" else "4"
    return launch(
        stack,
        root,
        lane,
        [ROOT / "target/debug/worker"],
        REDIS_URL=database(lane),
        LISTEN_ADDR=f"127.0.0.1:{19380+LANES.index(lane)}",
        BACKEND_URL=url,
        BACKEND_KIND="vllm",
        MODEL=MODEL,
        BACKEND_BEARER_TOKEN_FILE=str(tokens.path),
        BACKEND_HEALTH_PATH="/health",
        WORKER_CONCURRENCY=size,
        WORKER_PREFETCH=size,
        BACKEND_REQUEST_TIMEOUT="900",
        BACKEND_IDLE_TIMEOUT="60",
        VISIBILITY_TIMEOUT_MS="960000",
        WORKER_ENV="cloudrun",
    )


def ready(url, proc):
    for _ in range(100):
        if proc.poll() is not None:
            raise RuntimeError(f"{url} exited during startup")
        try:
            requests.get(url + "/healthz", timeout=3).raise_for_status()
            return
        except requests.ConnectionError:
            time.sleep(0.1)
    raise TimeoutError(url)


def setup(stack, root, tmp):
    proc = launch(
        stack,
        root,
        "redis",
        [
            "redis-server",
            "--bind",
            "127.0.0.1",
            "--port",
            str(PORT),
            "--save",
            "",
            "--appendonly",
            "no",
            "--dir",
            tmp,
        ],
    )
    if redis.Redis.from_url(database("chat")).info("server")["process_id"] != proc.pid:
        raise RuntimeError("Expected fresh Redis")
    for lane, url in [("elastic", LIVE), ("warm", CONTROL)]:
        gateway = launch(
            stack,
            root,
            "gateway-" + lane,
            [ROOT / "target/debug/gateway"],
            REDIS_URL=database(lane),
            CHAT_REDIS_URL=database("chat"),
            LISTEN_ADDR=urlsplit(url).netloc,
        )
        ready(url, gateway)


def verify(prefix, services):
    if not re.fullmatch(r"s2z-pair-[0-9a-f]{10}", prefix):
        raise ValueError("Unknown trial name")
    for lane in LANES:
        name = f"{prefix}-{lane}"
        url = gcloud(
            "run", "services", "describe", name, f"--region={REGION}", "--format=value(status.url)"
        ).strip()
        if not url or services[lane]["service"] != name or services[lane]["url"] != url:
            raise ValueError("Service does not match project")


def snapshot(root):
    stats = requests.get("http://127.0.0.1:19382/metrics", timeout=5)
    stats.raise_for_status()
    return [
        line
        for line in stats.text.splitlines()
        if line.startswith(("worker_backend_retries_total", "worker_jobs_completed_total"))
    ]


def manage(stack, root, services, tokens, client, future):
    from hybrid_cool import control
    from collections import Counter

    totals = Counter()

    def restart():
        return worker(stack, root, services, tokens, "elastic", True)

    proc = restart()

    def resume():
        nonlocal proc
        proc = restart()

    def pause():
        for line in snapshot(root):
            key, value = line.rsplit(" ", 1)
            totals[key] += int(value)
        stop(proc)
        (root / "retry-metrics.txt").write_text(
            "".join(f"{k} {v}\n" for k, v in sorted(totals.items(), reverse=True))
        )

    control(client, services["elastic"]["service"], pause, resume, future.done, root)


def trial(root, packed=False):
    services = json.loads((root / "services.json").read_text())
    verify(root.name, services)
    with ExitStack() as stack:
        tmp = stack.enter_context(tempfile.TemporaryDirectory())
        setup(stack, root, tmp)
        tokens = TokenFile(Path(tmp))
        stack.callback(tokens.stop.set)
        for lane in ["chat", "warm"]:
            worker(stack, root, services, tokens, lane, packed)
            requests.get(
                services[lane]["url"] + "/health", headers=tokens.header(), timeout=180, allow_redirects=False
            ).raise_for_status()
        start, end = window(time.time())
        write_json(root / "window.json", dict(start_ms=start * 1000, end_ms=end * 1000))
        print("Ready", start, end, flush=True)
        time.sleep(max(0, start - time.time()))
        # The worker probes its backend once at startup. Launch after the first jobs arrive.
        from concurrent.futures import ThreadPoolExecutor

        with ThreadPoolExecutor(1) as pool:
            future = pool.submit(run_trace, LIVE, DURATION, 1080, 14.3, control=CONTROL)
            client = redis.Redis.from_url(database("elastic"))
            for _ in range(500):
                if client.xlen("jobs"):
                    break
                time.sleep(0.01)
            if packed:
                manage(stack, root, services, tokens, client, future)
            else:
                worker(stack, root, services, tokens, "elastic")
            result = future.result()
        if not packed:
            (root / "retry-metrics.txt").write_text("\n".join(sorted(snapshot(root), reverse=True)) + "\n")
        counts = {lane: redis.Redis.from_url(database(lane)).xlen("jobs") for lane in LANES}
        valid = (
            result["valid"]
            and all(n == 100 for n in counts.values())
            and abs(result["start_unix_s"] - start) < 1
        )
        write_json(root / "trace.json", {**result, "counts": counts, "valid": valid})
        print(counts, valid, result["chat"], result["batch"], result["control"])


if __name__ == "__main__":
    target = Path(sys.argv[1]).resolve()
    if (target / "window.json").exists():
        raise SystemExit("Existing trial")
    try:
        trial(target, "--packed" in sys.argv)
    finally:
        (target / "release").touch()
