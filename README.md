# scale-to-zero-inference

Async LLM inference that costs nothing when idle. A Rust gateway queues jobs in Redis Streams, KEDA scales model workers from 0 to N, no job is lost, and every second of cold start is measured.

## Problem

An always-on inference worker bills for every idle hour. Batch and async workloads can wait, so workers should scale to zero and come back on demand.
The hard parts are not losing jobs while capacity disappears and knowing where cold start time goes.
This repo builds that path on Kubernetes and measures it on a local kind cluster and on GKE (CPU only).

## Architecture

```mermaid
flowchart LR
  C[client] -- "POST /v1/jobs (202 + job_id)" --> G[Rust gateway]
  C -- "GET /v1/jobs/{id}" --> G
  G -- XADD --> R[(Redis Stream jobs<br/>group workers)]
  G -- "HGET job:{id}" --> R
  R -- XREADGROUP --> W[Rust worker sidecar]
  W -- "POST /v1/chat/completions (stream)" --> B[model backend<br/>Ollama on GKE, vLLM on CARC]
  W -- "Lua complete, XACK" --> R
  K[KEDA ScaledObject<br/>redis-streams lagCount] -- "0..N replicas" --> W
  A[GKE cluster autoscaler] -- "CPU worker pool 0..N" --> W
  P[Prometheus and Grafana] -. /metrics .-> G
  P -. /metrics .-> W
  T[cold-start profiler] -. "Redis timestamps + Kubernetes events" .-> R
```

Source of truth: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), section 2.

## Run locally

Requirements: Rust (stable), [uv](https://docs.astral.sh/uv/), Docker (or Colima), kind, kubectl, helm.

```bash
make build      # cargo build --workspace
make test       # fmt, clippy -D warnings, cargo test, pytest
make up-compose # Phase 1 docker compose stack (gateway, worker, Redis)
make up         # kind cluster with KEDA, Redis, gateway and worker
make down       # delete the kind cluster
```

## Results

Every number below is listed with its source file in [docs/numbers.md](docs/numbers.md). Method, image digests, seeds and exclusions are in [docs/results.md](docs/results.md).

### Local (docker compose and kind)

Phase 1 compose runs used Ollama with `qwen2.5:0.5b`. Local kind runs (smoke, E3, E1) used `llm-d-inference-sim` in place of a real model, so they test queueing, scaling and recovery, not model speed.

| Run | Jobs | Done | Lost | Duplicates |
|---|---:|---:|---:|---:|
| Phase 1 compose, run 1 | 100 | 100 | 0 | 0 |
| Phase 1 compose, run 2 | 100 | 100 | 0 | 0 |
| Smoke (scale 0 to 3 and back to 0) | 50 | 50 | 0 | n/a |
| E3 kill | 200 | 200 | 0 | 0 |
| E3 scaledown | 200 | 200 | 0 | 0 |
| E3 redis | 200 | 200 | 0 | 0 |

Local smoke: KEDA activated 2115 ms after enqueue and peaked at 3 ready replicas. Local cold start (E1, 3 accepted runs): median 6120 ms, max 6541 ms enqueue to first token.

### GKE E1 and E2 cold starts (CPU, Ollama, qwen2.5:0.5b)

Enqueue to first token, median and max over accepted runs, starting from zero worker nodes.

| Variant | Image | Image streaming | Runs | Median (ms) | Max (ms) |
|---|---|---|---:|---:|---:|
| E1 | stock Ollama, model pulled at start | off | 5 | 194981 | 197584 |
| E2a | model baked into image | off | 5 | 186156 | 211441 |
| E2b-stock | stock Ollama, model pulled at start | on | 5 | 115705 | 117277 |
| E2b-baked | model baked into image | on | 5 | 111325 | 150544 |

Median by phase (ms):

| Phase | E1 | E2a | E2b-stock | E2b-baked |
|---|---:|---:|---:|---:|
| Node provisioning | 64000 | 64000 | 68000 | 68000 |
| Image pull (reported) | 94352 | 100631 | 4829 | 7701 |
| Model load | 15917 | 7415 | 29704 | 13379 |
| Backend ready to first token | 2703 | 2512 | 4881 | 9818 |

E2b-baked cut the median from 194981 ms (E1) to 111325 ms, a 42.9 percent reduction. Image streaming did most of that work: baking alone (E2a) changed the median by only 4.5 percent, inside E1's own spread. Streaming moves image reads into container start and model load, which is why model load rises in E2b-stock.

### GKE E3 worker failures

Each scenario sent a 200-job burst (seed 42, 32-token cap).

| Scenario | Jobs | Done | Lost | Duplicates | Dead |
|---|---:|---:|---:|---:|---:|
| kill (25 ready worker pods force-deleted) | 200 | 200 | 0 | 0 | 0 |
| scaledown (KEDA to zero mid-burst) | 200 | 200 | 0 | 0 | 0 |
| node-delete (1 worker VM deleted) | 200 | 200 | 0 | 0 | 0 |

0 of 600 jobs were lost across the three scenarios.

### GKE E5 burst, idle, burst

50 jobs warm, 600 s idle (back to zero replicas and zero worker nodes), then 50 jobs cold.

| Phase | Jobs | TTFT p50 (ms) | TTFT p95 (ms) |
|---|---:|---:|---:|
| Warm | 50 | 41806 | 78051.45 |
| Cold | 50 | 242158 | 271144.1 |

### GPU scale-from-zero on Cloud Run (L4)

The same gateway, Redis Streams queue and Rust worker drive a vLLM v0.10.2 backend on Cloud Run with 1x NVIDIA L4 in europe-west1, min instances 0, max 1. The worker runs on a laptop and calls the private service with a Google identity token that it re-reads from a file on every request.

```mermaid
flowchart LR
  C[client] -->|POST /v1/jobs| G[Rust gateway]
  G -->|XADD| R[(Redis Streams)]
  W[Rust worker] -->|XREADGROUP, claim| R
  W -->|HTTPS + identity token| CR[Cloud Run service<br/>vLLM v0.10.2<br/>1x L4, min 0, max 1]
  CR -.->|weights| HF[Hugging Face]
```

The baked image in eager mode (E2b) had the lowest observed median enqueue-to-first-token latency at 68979 ms over 5 valid trials in europe-west1. Several other configurations had overlapping ranges. [Cloud Run cold-start comparison](docs/results.md#cloud-run-cold-starts)

vLLM's own boot log (E1 medians): weight download 60.20 s, model load 62.33 s, torch.compile 30.7 s, CUDA graph capture 4.0 s, engine init 38.49 s. Eager mode removes compile and graph capture and cuts engine init to 2.0 s.

Model size (E6, eager, 3 valid trials each, enqueue to first token median in ms): `qwen2.5-0.5b` 83755, `qwen2.5-1.5b` 128111, `qwen2.5-7b-awq` 200071. Weight download medians were 14.73 s, 56.36 s and 114.30 s, so download drives most of the growth. [Model size table](docs/results.md#cloud-run-cold-start-by-model-size-e6)

- E5 completed both 50-job bursts. The 600 s idle gap matched Cloud Run's documented maximum idle retention for GPU instances. The second burst was warm, with a p50 of 5222 ms. [Burst comparison](docs/results.md#cloud-run-bursts)
- E5b completed both 50-job bursts. The second burst started cold after a 1200 s gap and had a p50 of 135251 ms. [Burst comparison](docs/results.md#cloud-run-bursts)
- E3 completed 196 of 200 jobs in the original run, with four still running when collection stopped. The cause of those stalls is unproven. After the worker stream-timeout fix, the rerun completed 200 of 200 jobs with no lost jobs or duplicate completions. [Revision replacement results](docs/results.md#cloud-run-revision-replacement)
- E7 throughput (eager, 128 max tokens): 49.5 tokens/s at concurrency 1, 169.6 at 4, 574.4 at 16, 934.2 at 32. The non-eager run failed the acceptance checks. [Throughput table](docs/results.md#cloud-run-throughput-by-concurrency-e7) · [Exclusions](docs/results.md#cloud-run-exclusions)
- E4 estimates costs from Cloud Monitoring and Cloud Run list prices, including a full development session and separate burst windows. [Cost comparison](docs/results.md#cloud-run-cost)

### CARC GPU

CARC runbook ready, not yet run. Scripts, static binaries and a result collector are in [carc/](carc/) with status in [docs/carc_report.md](docs/carc_report.md). There are no CARC results in this repo.

## Tradeoffs

- Cost vs latency: at zero the worker pool costs nothing, but the first request waits for a node, an image and a model. On GKE that was 111325 ms at best (E2b-baked median).
- Scale-to-zero is the wrong choice for chat with a tight time-to-first-token target. It fits async and batch work that can wait minutes. Interactive traffic needs a warm floor of at least one replica.
- Image streaming beat baking the model into the image. It also shifts cost into model load, so the gain depends on image layout.

## Honest framing

The GKE trial proves CPU scale-to-zero with a small model (`qwen2.5:0.5b` on e2-standard-4 workers). The only GPU claim is GPU scale-from-zero on Cloud Run (L4). There are no GKE GPU or CARC GPU results. The CARC GPU path (vLLM, Slurm) is a separate runbook that has not run yet.

## Known limits

- Ollama has no `/metrics` endpoint, so the `s2z-backend` Prometheus target is down on GKE.
- Excluded attempts: the first local smoke attempt (job submission error), the first GKE smoke attempt (profiler captured no worker node or phase timings), one E2b-stock attempt (image import in progress, pull fell back), and one local E1 profile (prior-run activation sample). Details in [docs/results.md](docs/results.md).
- Image streaming was enabled on the worker pool with gcloud during the trial, not in Terraform, so `infra/gke` drifts from what ran.
- `infra/gke/main.tf` uses `remove_default_node_pool`, which the Google provider marks as deprecated.
- `shellcheck` was not run on the CARC scripts in the final check (not installed locally).
- CARC jobs 15107186 and 15107187 (moved to gpu A40 on 2026-11-29): state not verified.
- Each GKE variant has 5 accepted runs, so differences are not tested for significance.

## Next steps

1. Run the CARC GPU jobs and collect E1-C, E2-C and E5 with `carc/collect_results.sh`.
2. Close analyzer test gaps: `tools/analyze.py` reads burst CSVs, and `tools/summarize_cold_start.py` handles the phase comparison.

## Development

Requirements: Rust (stable), [uv](https://docs.astral.sh/uv/), Docker.

```bash
docker run -d --name s2z-redis -p 6379:6379 redis:7   # Redis for tests and local runs
export REDIS_URL=redis://127.0.0.1:6379
make test                                              # fmt, clippy -D warnings, cargo test, pytest
cargo run -p gateway                                   # listens on 0.0.0.0:8080
```

Gateway configuration (env): `REDIS_URL`, `LISTEN_ADDR` (default `0.0.0.0:8080`), `MAX_QUEUE` (1000), `SYNC_TIMEOUT` seconds (30), `STREAM_MAXLEN` (100000).

### API examples

Submit a job (202 with `job_id`; 429 with `Retry-After` when the backlog exceeds `MAX_QUEUE`):

```bash
curl -s -X POST localhost:8080/v1/jobs \
  -H 'content-type: application/json' \
  -H 'Idempotency-Key: demo-1' \
  -d '{"messages":[{"role":"user","content":"Say hi"}],"max_tokens":32}'
```

Read it, or long-poll up to 30 s until it finishes:

```bash
curl -s localhost:8080/v1/jobs/<job_id>
curl -s 'localhost:8080/v1/jobs/<job_id>?wait=30'
```

OpenAI-compatible call (waits up to `SYNC_TIMEOUT`, else 202 with a `Location` header):

```bash
curl -s -X POST localhost:8080/v1/chat/completions \
  -H 'content-type: application/json' \
  -d '{"model":"qwen2.5:0.5b","messages":[{"role":"user","content":"Say hi"}]}'
```

Metrics and health:

```bash
curl -s localhost:8080/metrics
curl -s localhost:8080/healthz
```

## License

MIT
