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

## GKE chaos

| Example | Expected result |
|---|---|
| `chaos.py kill --environment gke --kubeconfig PATH --context CONTEXT` | Delete one seeded, ready worker pod at the first eligible poll, then at least 20 seconds apart while accepted jobs are active. |
| `chaos.py scaledown --environment gke --kubeconfig PATH --context CONTEXT` | Set `autoscaling.keda.sh/paused-replicas` to `0` for 30 seconds and remove it in cleanup. Reject an existing pause. The pod grace period can extend beyond the annotation window. |
| `chaos.py node-delete --environment gke --kubeconfig PATH --context CONTEXT` | Submit the burst and print the exact deletion command for a ready worker's node with both worker-pool labels and an identity matching the selected GKE context. With `--confirm-node-delete`, invoke that same command. A missing or mismatched identity prevents deletion. |
| Redis job hashes show `done`, `failed`, `dead`, a missing hash, and a job still running at the deadline | Report one of each terminal outcome including `lost`, plus one `unresolved`. Sum per-job duplicate completions through the loopback Redis forward on port 26379 after the worker drain. A failed fault, failed drain, missing status, or timeout yields a failure exit code. |

## GKE Image streaming

| Example | Expected result |
|---|---|
| The stock Ollama job completes from an idle worker pool and its node reports an `ImageStreaming` event for the stock image | Count the attempt toward the stock series. Save its profiler timings, streaming event and zero-capacity checks in a new run directory. |
| The baked Ollama job completes but its node has no streaming event for that image | Keep the attempt and its timings. Report missing streaming evidence and exclude it from the streaming comparison. |
| Both streaming series finish | Compare the median and maximum phase timings and enqueue-to-first-token latency against the corresponding baselines. Restore the stock image and verify zero worker nodes. |
