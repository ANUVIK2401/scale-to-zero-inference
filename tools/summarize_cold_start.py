"""Compare per-phase cold-start durations between two sets of profiler runs."""

import argparse
import json
import statistics
from collections.abc import Sequence
from pathlib import Path

PHASES = (
    ("node_provisioning_ms", "Node provisioning"),
    ("image_pull_ms", "Image pull"),
    ("model_load_ms", "Model load"),
    ("cold_to_first_token_ms", "Total (enqueue to first token)"),
)

Runs = dict[str, dict[str, int]]


def load_runs(folder: Path) -> Runs:
    """Read outcome.json of every passed run under folder, keyed by run id."""
    runs: Runs = {}
    for path in sorted(folder.glob("*/outcome.json")):
        outcome = json.loads(path.read_text())
        if outcome.get("passed") is True:
            runs[path.parent.name] = {key: outcome[key] for key, _ in PHASES}
    return runs


def stats(runs: Runs, key: str) -> tuple[float, int]:
    values = [run[key] for run in runs.values()]
    return statistics.median(values), max(values)


def fmt(value: float) -> str:
    return str(int(value)) if value == int(value) else f"{value:.1f}"


def delta(base: float, variant: float) -> str:
    if base == 0:
        return "n/a"
    return f"{fmt(variant - base)} ({(variant - base) / base * 100:+.1f}%)"


def table(baseline: Runs, variant: Runs) -> list[str]:
    lines = [
        "| Phase | E1 median (ms) | E1 max (ms) | E2a median (ms) | E2a max (ms) | Median change E2a vs E1 (ms) |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for key, label in PHASES:
        base_median, base_max = stats(baseline, key)
        var_median, var_max = stats(variant, key)
        lines.append(f"| {label} | {fmt(base_median)} | {base_max} | {fmt(var_median)} | {var_max} "
                     f"| {delta(base_median, var_median)} |")
    return lines


def render(baseline: Runs, variant: Runs, baseline_dir: Path, variant_dir: Path) -> str:
    lines = ["# E1 versus E2a cold start on GKE", "",
             f"E1 (stock Ollama image, model pulled at start): {len(baseline)} passed runs in `{baseline_dir}`.",
             f"E2a (model baked into the image): {len(variant)} passed runs in `{variant_dir}`.",
             "Every value comes from the `outcome.json` of a passed run. Failed runs are excluded.", ""]
    lines += table(baseline, variant)
    for name, runs in (("E1", baseline), ("E2a", variant)):
        lines += ["", f"{name} runs (ms, node provisioning / image pull / model load / total):", ""]
        lines += [f"- `{run_id}`: " + " / ".join(str(values[key]) for key, _ in PHASES)
                  for run_id, values in runs.items()]
    return "\n".join(lines) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path, help="folder of E1 run folders")
    parser.add_argument("variant", type=Path, help="folder of E2a run folders")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    baseline, variant = load_runs(args.baseline), load_runs(args.variant)
    if not baseline or not variant:
        parser.error("both folders need at least one passed run")
    if args.out.exists():
        parser.error(f"{args.out} exists; refusing to overwrite")
    args.out.write_text(render(baseline, variant, args.baseline, args.variant))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
