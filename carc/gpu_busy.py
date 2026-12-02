#!/usr/bin/env python3
"""Integrate NVIDIA's sampled GPU utilization over the valid sample intervals."""

import argparse
import csv
from datetime import datetime
import json
from pathlib import Path


def summarize(stream):
    rows = csv.reader(stream)
    next(rows, None)
    samples, observed, busy, gaps = 0, 0.0, 0.0, 0
    previous = None
    for stamp, percent in rows:
        timestamp = datetime.strptime(stamp.strip(), "%Y/%m/%d %H:%M:%S.%f")
        utilization = int(percent.strip().rstrip("%").strip())
        if not 0 <= utilization <= 100:
            raise ValueError(f"Invalid GPU utilization: {percent}")
        samples += 1
        if previous is not None:
            interval = (timestamp - previous).total_seconds()
            if 0 < interval <= 2.5:
                observed += interval
                busy += interval * utilization / 100
            else:
                gaps += 1
        previous = timestamp
    if not observed:
        raise ValueError("Need at least two GPU samples with a valid interval")
    return samples, observed, busy, gaps


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace", nargs="?", type=Path)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    if args.dry_run:
        print("Read nvidia-smi CSV and integrate utilization over observed sample intervals")
        return
    if args.trace is None:
        parser.error("trace is required")
    with args.trace.open() as stream:
        samples, observed, busy, gaps = summarize(stream)
    print(json.dumps({"samples": samples, "observed_seconds": round(observed, 6),
                      "gpu_busy_seconds": round(busy, 6), "gaps": gaps}, indent=2))


if __name__ == "__main__":
    main()
