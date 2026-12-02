#!/usr/bin/env python3
"""Measure a fresh vLLM process through its first nonempty completion token."""

import argparse
import contextlib
import http.client
import json
import os
from pathlib import Path
import signal
import subprocess
import time
import urllib.error
import urllib.request


@contextlib.contextmanager
def service(command, log):
    with log.open("wb") as stream:
        process = subprocess.Popen(command, stdout=stream, stderr=subprocess.STDOUT,
                                   start_new_session=True)
    try:
        yield process
    finally:
        for sig, timeout in ((signal.SIGTERM, 8), (signal.SIGKILL, 5)):
            try:
                os.killpg(process.pid, sig)
            except ProcessLookupError:
                break
            try:
                process.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                continue
            # The group can still contain children after the parent exits.
            if sig == signal.SIGKILL:
                break
            time.sleep(0.2)


def wait_health(url, process, deadline, *, clock=time.monotonic, sleep=time.sleep):
    while clock() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"vLLM exited before health probe: {process.returncode}")
        try:
            with urllib.request.urlopen(url + "/health", timeout=1) as response:
                if response.status == 200:
                    return clock()
        except (urllib.error.URLError, TimeoutError, http.client.HTTPException):
            sleep(0.2)
    raise TimeoutError("vLLM /health did not become ready")


def first_token(url, model, *, clock=time.monotonic, timeout=60):
    payload = json.dumps({"model": model, "prompt": "The capital of France is",
                          "max_tokens": 4, "temperature": 0, "stream": True}).encode()
    request = urllib.request.Request(url + "/v1/completions", payload,
                                     headers={"Content-Type": "application/json"})
    deadline = clock() + timeout
    with urllib.request.urlopen(request, timeout=timeout) as response:
        for line in response:
            received = clock()
            if received > deadline:
                raise TimeoutError("First token deadline exceeded")
            if not line.startswith(b"data:"):
                continue
            data = line[5:].strip()
            if data == b"[DONE]":
                break
            for choice in json.loads(data).get("choices", []):
                if choice.get("text"):
                    return received
    raise RuntimeError("Completion stream ended without a token")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int)
    parser.add_argument("--model")
    parser.add_argument("--log", type=Path)
    parser.add_argument("--health-timeout", type=int, default=180)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    if args.dry_run:
        print("Start vLLM, poll /health, stream /v1/completions, record elapsed seconds, stop vLLM")
        return
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not all((args.port, args.model, args.log, command)) or args.health_timeout <= 0:
        parser.error("--port, --model, --log and a vLLM command are required")
    url = f"http://127.0.0.1:{args.port}"
    started = time.monotonic()
    with service(command, args.log) as process:
        try:
            ready = wait_health(url, process, started + args.health_timeout)
            print(f"{ready - started:.6f}", end=",", flush=True)
            token = first_token(url, args.model)
            print(f"{token - started:.6f},{token - ready:.6f}", flush=True)
        except (OSError, RuntimeError, ValueError, http.client.HTTPException) as error:
            parser.exit(1, f"{error}. See {args.log}\n")


if __name__ == "__main__":
    main()
