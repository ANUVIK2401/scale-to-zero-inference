# Local acceptance

Work from the repository root and keep each run in a new directory.

| Check | Example and expected result |
|---|---|
| Compose | Submit the requested burst to the host-backed Ollama worker. Every accepted ID finishes as done. Record missing IDs and the worker duplicate-counter delta. |
| Load tool | A queued job that becomes done writes one terminal row with its ID and timestamps. An empty burst makes no API calls. An accepted ID returning HTTP 404 is lost. A timed-out request or a nonterminal status stays unresolved. |
| Local smoke | Start at zero worker replicas. Submit the smoke burst, observe activation, verify all jobs finish, and wait for replicas to return to zero. |
| E3 | Record worker deletion, forced scale-down, and Redis restart during their bursts. Record the short-cooldown long-job behavior, recovery, and mitigation. Every accepted ID reaches a terminal state. |
| Observability | Capture live Prometheus targets and dashboard evidence. From an idle kind deployment, each profiler run records job timing and Kubernetes events. Node provisioning is empty on kind. |
| Analysis | A latency series of 1 and 3 seconds has a linear p50 of 2 seconds and p95 of 2.9 seconds. A timestamp with no interval yields no duration. |
| Images | Local image inspection reports linux/amd64 for gateway and worker tags built with buildx. |

## GKE load

| Example | Expected result |
|---|---|
| `load_test.py --environment gke --burst-idle-burst --burst 2 --idle-seconds 600 --seed 42 --out /tmp/gke-load-example` | Use `http://127.0.0.1:28080`. Collect the first two jobs, wait 600 seconds, and submit the same two seeded prompts with distinct idempotency keys. The new directory contains a phase-tagged `jobs.csv` and `settings.json`. The timer does not measure worker capacity. The gateway does not report image digests or KEDA settings, so those run fields are null. |
| `--idle-seconds 0` or an existing `--out` | Zero idle is allowed. An existing directory is rejected before sending jobs. Negative or nonfinite idle is invalid. |
| A submission fails halfway through a burst | Retain the accepted IDs and their outcomes, record the submission error, and return a failure exit code. |
