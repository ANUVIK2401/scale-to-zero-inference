"""Provision three private, short-lived Cloud Run lanes for one paired test."""

import json
import os
import re
import signal
import subprocess
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, wait
from pathlib import Path

from cloudrun_bench import REGION, RESULTS, deploy_args, gcloud, write_json

LANES = ("chat", "warm", "elastic")
MODEL = "qwen2.5-1.5b"
REGIONAL = f"--region={REGION}"


def flags(lane):
    if lane not in LANES:
        raise ValueError(lane)
    minimum = int(lane != "elastic")
    repo = os.getenv("S2Z_BAKED_REPO")
    if repo is not None and not re.fullmatch(r"[a-z][a-z0-9-]{0,61}[a-z0-9]", repo):
        raise ValueError("Invalid regional repository name")
    args = deploy_args("baked" if repo else "hf", MODEL, True)
    if repo:
        args = [x.replace("/s2z-cloudrun/", f"/{repo}/") for x in args]
    return [
        f"--min-instances={minimum}" if x.startswith("--min-instances=") else x
        for x in args
    ]


def provision(pair):
    lane, name = pair
    try:
        gcloud(
            "run",
            "deploy",
            name,
            REGIONAL,
            "--no-deploy-health-check",
            "--scaling=auto",
            *flags(lane),
            timeout=720,
        )
        info = json.loads(gcloud("run", "services", "describe", name, REGIONAL, "--format=json"))
        revision = info["status"]["latestReadyRevisionName"]
        digest = gcloud(
            "run", "revisions", "describe", revision, REGIONAL, "--format=value(status.imageDigest)"
        ).strip()
        print(name, revision, digest, flush=True)
        return lane, dict(
            service=name, url=info["status"]["url"], revision=revision, image=digest, args=flags(lane)
        )
    except subprocess.CalledProcessError as e:
        print(e.stderr[-1800:], flush=True)
        raise


def teardown(name):
    for _ in range(3):
        try:
            gcloud("run", "services", "delete", name, REGIONAL, timeout=120)
            print("Deleted", name, flush=True)
            return
        except subprocess.CalledProcessError as e:
            if "not found" in e.stderr.lower() or "could not be found" in e.stderr.lower():
                return
            print(e.stderr[-500:], flush=True)
        except subprocess.TimeoutExpired:
            print("Delete timed out", name, flush=True)
        time.sleep(5)
    raise RuntimeError(f"Check cleanup for {name}")


def lease():
    prefix = "s2z-pair-" + uuid.uuid4().hex[:10]
    root = RESULTS / "hybrid" / prefix
    root.mkdir(parents=True)
    print(root, flush=True)
    names = {lane: f"{prefix}-{lane}" for lane in LANES}
    write_json(root / "names.json", names)
    deadline = time.monotonic() + 55 * 60
    with ThreadPoolExecutor(3) as pool:
        futures = []
        try:
            futures = [pool.submit(provision, pair) for pair in names.items()]
            wait(futures)
            services = dict(f.result() for f in futures)
            if len({v["image"] for v in services.values()}) != 1 or not services["chat"]["image"]:
                raise RuntimeError("Unverified image match")
            write_json(root / "services.json", services)
            while time.monotonic() < deadline and not (root / "release").exists():
                time.sleep(2)
        finally:
            wait(futures)
            list(pool.map(teardown, names.values()))
            remaining = gcloud(
                "run", "services", "list", REGIONAL, "--format=value(metadata.name)"
            ).splitlines()
            if set(remaining).intersection(names.values()):
                raise RuntimeError(f"Cleanup incomplete for {prefix}")


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lease-three-l4", action="store_true", required=True)
    parser.parse_args()
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    lease()
