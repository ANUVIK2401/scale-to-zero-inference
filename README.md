# Scale-to-Zero LLM Inference

**44.1% less billable GPU time than two warm GPUs. Chat p50 was 414 ms.**

A Rust gateway routes live chat to a warm GPU and queues asynchronous jobs in Redis Streams. A second GPU starts for batch work and scales to zero when the queue drains.

[**Watch the narrated V13 demo · 1:46**](https://s2z-inference.vercel.app/) · [Benchmark method and raw results](docs/hybrid.md) · [Download MP4](https://s2z-inference.vercel.app/s2z-demo.mp4)

[![Watch the demo showing how workers recover interrupted jobs](showcase/s2z-demo-loop.gif)](https://s2z-inference.vercel.app/)

In a 24-minute Cloud Run L4 trial, 100 chats and 100 batch jobs completed using **26.8 GPU-minutes** versus **48.0** with both GPUs warm. Packaging model weights in the image brought batch job p50 from **137.0 to 74.4 seconds** across runs. Chat p50 changed by less than 1 ms. Separate failure tests lost **0 of 800 jobs**.

[![CI](https://github.com/ANUVIK2401/scale-to-zero-inference/actions/workflows/ci.yml/badge.svg)](https://github.com/ANUVIK2401/scale-to-zero-inference/actions/workflows/ci.yml)
![Rust](https://img.shields.io/badge/Rust-Tokio%20%7C%20Axum-orange?logo=rust)
![Python](https://img.shields.io/badge/Python-tools%20%7C%20pytest-blue?logo=python)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
![GKE](https://img.shields.io/badge/GKE-CPU%20scale%20from%200%20nodes-4285F4?logo=googlecloud)
![Cloud Run L4](https://img.shields.io/badge/Cloud%20Run-NVIDIA%20L4-4285F4?logo=googlecloud)
![KEDA](https://img.shields.io/badge/KEDA-redis--streams%20scaler-326CE5)
![Redis Streams](https://img.shields.io/badge/Redis-Streams-DC382D?logo=redis)
![vLLM](https://img.shields.io/badge/vLLM-v0.10.2-555555)

## Results at a glance

| Result | Value | Source |
|---|---|---|
| Jobs lost under GKE chaos (pod kills, forced scale-down, worker VM deletion) | 0 of 600 | [kill](results/gke/e3/kill/20261129T213512Z-e316b3d2/outcome.json) · [scaledown](results/gke/e3/scaledown/20261129T215402Z-bde4c773/outcome.json) · [node-delete](results/gke/e3/node-delete/20261129T220907Z-3c7a9f4d/outcome.json) |
| Jobs lost across 2 live Cloud Run revision replacements | 0 of 200 (0 duplicates, 42 redelivered) | [summary.json](results/cloudrun-gpu/e3/20261203T060500Z-febab646/summary.json) |
| GKE cold start, median enqueue to first token | 194981 ms to 111325 ms (42.9 percent cut) | [summary.md](results/gke/e2/summary.md) |
| Cloud Run L4 GPU cold start, median enqueue to first token | 175764 ms to 68979 ms (60.8 percent cut) | [E1](results/cloudrun-gpu/e1/20261202T221242Z-76c10ec5/summary.json) · [E2b eager](results/cloudrun-gpu/e2b-eager/20261203T184913Z-9b27ef64/summary.json) |
| Hybrid L4 trial, 100 chats + 100 batch jobs | 414 ms median chat, 44.1% less billable instance time vs both warm. On-demand job p50 fell from 137.0 to 74.4 s. | [Method and tradeoffs](docs/hybrid.md) · [Raw results](results/cloudrun-gpu/hybrid/s2z-pair-85af533c80/summary.json) |
| Warm vs cold second burst on Cloud Run, p50 | 5222 ms vs 135251 ms | [E5](results/cloudrun-gpu/e5/20261203T030630Z-d8274296/summary.json) · [E5b](results/cloudrun-gpu/e5b/20261203T181328Z-ad410d8c/summary.json) |
| Throughput on one L4, concurrency 1 to 32 | 49.5 to 934.2 tokens/s | [throughput.csv](results/cloudrun-gpu/e7/20261203T035303Z-9a9d3b06/throughput.csv) |
| Cloud Run usage through Dec 3, excluding hybrid trials | 10.065 GPU hours, $14.30 computed, not billed | [billing.json](results/cloudrun-gpu/accounting/20261203T194533Z-2872acb3/billing.json) |

See the [experiment records](docs/numbers.md) and [hybrid trial methodology](docs/hybrid.md) for sources and limitations.

## What I built

- **At-least-once delivery with no lost jobs.** Jobs go into a Redis Stream consumer group. A worker that dies leaves its job pending, and a reclaimer hands it to another worker. Completion is an idempotent Lua script: it marks the job done only once and counts any later completion as a duplicate instead of overwriting the result. The worker then acknowledges the message.
- **Scale to zero on CPU nodes.** On GKE, a KEDA `redis-streams` scaler (lagCount and pendingEntriesCount) moves workers between 0 and N, and the cluster autoscaler adds and removes the worker node pool from 0.
- **Scale from zero on an L4 GPU.** The same gateway, queue and worker drive vLLM on Cloud Run with min instances 0. The worker retries 429 while the instance boots, sends a refreshed identity token, and drops stalled streams so the job returns to the queue.
- **Cold start profiled by phase.** A profiler joins Redis timestamps with Kubernetes events (GKE) or Cloud Run and vLLM logs (Cloud Run) to split cold start into node provisioning, image pull, model load and first token.
- **Chaos testing.** Force-deleted worker pods, forced scale-down, worker VM deletion and live Cloud Run revision replacement, each under a 200-job burst, with lost and duplicate counts read from Redis.
- **Cost accounting.** Billable instance time read from Cloud Monitoring and priced at list price, compared to an always-on instance over the same window.

## Architecture

```mermaid
flowchart LR
  C[Client] -->|"POST /v1/jobs, 202 + job_id"| G[Rust gateway]
  G -->|XADD| R[("Redis Stream jobs, group workers")]
  W[Rust worker] -->|"XREADGROUP, reclaim"| R
  W -->|"Lua complete, then XACK"| R
  subgraph GKE["GKE, CPU"]
    K[KEDA redis-streams scaler]
    A[Cluster autoscaler]
    O["Ollama qwen2.5:0.5b"]
  end
  subgraph CR["Cloud Run, 1x L4, min 0"]
    V[vLLM v0.10.2]
  end
  K -->|"0..N replicas"| W
  A -->|"worker nodes 0..N"| W
  W -->|"stream completions"| O
  W -->|"HTTPS + identity token"| V
  P[Prometheus and Grafana] -.->|scrape| G
  P -.->|scrape| W
```

Request flow:

1. The client posts a job; the gateway writes it to the Redis Stream and returns `202` with a job ID.
2. Queue lag wakes capacity: KEDA and the cluster autoscaler on GKE, or the first request on Cloud Run.
3. A worker claims the job, streams the completion from the backend, completes it with one idempotent Lua call and acknowledges it.
4. If the worker or backend disappears mid-job, the job stays pending and the reclaimer redelivers it.

## Cold start, before and after

### GKE (CPU, Ollama, qwen2.5:0.5b, from 0 worker nodes)

| Variant | Median (ms) | Range (ms) | Valid runs | Source |
|---|---:|---:|---:|---|
| E1 stock image | 194981 | 183216 to 197584 | 5 of 5 | [summary.md](results/gke/e2/summary.md) |
| E2a model baked into image | 186156 | 183527 to 211441 | 5 of 5 | [summary.md](results/gke/e2/summary.md) |
| E2b-stock image streaming | 115705 | 108336 to 117277 | 5 of 6 | [summary.md](results/gke/e2/summary.md) |
| E2b-baked streaming + baked model | 111325 | 97214 to 150544 | 5 of 5 | [summary.md](results/gke/e2/summary.md) |

| Phase median (ms) | E1 | E2b-stock | E2b-baked |
|---|---:|---:|---:|
| Node provisioning | 64000 | 68000 | 68000 |
| Image pull (reported) | 94352 | 4829 | 7701 |
| Model load | 15917 | 29704 | 13379 |

Image streaming did most of the work. It also moves image reads into container start and model load, which is why model load rises for E2b-stock.

### Cloud Run (1x NVIDIA L4, vLLM v0.10.2, Qwen2.5-1.5B fp16, europe-west1)

| Setup | Median (ms) | Range (ms) | Valid runs | Source |
|---|---:|---:|---:|---|
| E1 Hugging Face download | 175764 | 157815 to 192122 | 5 of 7 | [summary.json](results/cloudrun-gpu/e1/20261202T221242Z-76c10ec5/summary.json) |
| E2c Hugging Face, eager | 149935 | 131817 to 189861 | 5 of 5 | [summary.json](results/cloudrun-gpu/e2c/20261203T013117Z-977fc07c/summary.json) |
| E2a Cloud Storage volume | 165066 | 159001 to 173585 | 5 of 7 | [summary.json](results/cloudrun-gpu/e2a/20261203T182425Z-4bb47f59/summary.json) |
| E2a Cloud Storage volume, eager | 125579 | 123564 to 127333 | 5 of 7 | [summary.json](results/cloudrun-gpu/e2a/20261203T190301Z-699f8b80/summary.json) |
| E2b weights baked into image | 106946 | 102855 to 143138 | 5 of 7 | [summary.json](results/cloudrun-gpu/e2b/20261203T183043Z-4bbb33e5/summary.json) |
| E2b weights baked into image, eager | 68979 | 67135 to 69010 | 5 of 6 | [summary.json](results/cloudrun-gpu/e2b-eager/20261203T184913Z-9b27ef64/summary.json) |

Model size (eager, 3 valid runs each): 83755 ms for 0.5B, 128111 ms for 1.5B and 200071 ms for 7B AWQ, with weight download medians of 14.73 s, 56.36 s and 114.30 s. [Model size table](docs/results.md#cloud-run-cold-start-by-model-size-e6)

## Reliability

Each scenario sent a 200-job burst.

| Run | Fault | Accepted | Done | Lost | Duplicates | Source |
|---|---|---:|---:|---:|---:|---|
| GKE kill | 25 worker pods force-deleted | 200 | 200 | 0 | 0 | [outcome.json](results/gke/e3/kill/20261129T213512Z-e316b3d2/outcome.json) |
| GKE scaledown | KEDA forced to zero mid-burst | 200 | 200 | 0 | 0 | [outcome.json](results/gke/e3/scaledown/20261129T215402Z-bde4c773/outcome.json) |
| GKE node-delete | 1 worker VM deleted | 200 | 200 | 0 | 0 | [outcome.json](results/gke/e3/node-delete/20261129T220907Z-3c7a9f4d/outcome.json) |
| Cloud Run rerun | 2 live revision replacements, 42 redeliveries | 200 | 200 | 0 | 0 | [summary.json](results/cloudrun-gpu/e3/20261203T060500Z-febab646/summary.json) |

0 of 800 jobs were lost across these four runs. The first Cloud Run run left 4 of 200 jobs running at collection stop. The worker then got a stream idle timeout and a shared request deadline so a stalled call returns the job to the queue, and the rerun above finished 200 of 200.

## Latency and throughput

Burst, idle, burst (50 jobs per burst, p50 from job creation to completion on Cloud Run, time to first token on GKE):

| Run | Idle gap (s) | First burst p50 (ms) | Second burst p50 (ms) | Second burst | Source |
|---|---:|---:|---:|---|---|
| GKE E5 | 600 | 41806 (warm) | 242158 | Cold | [summary.json](results/gke/e5/20261129T222421Z-021af08b/summary.json) |
| Cloud Run E5 | 600 | 155269 | 5222 | Warm | [summary.json](results/cloudrun-gpu/e5/20261203T030630Z-d8274296/summary.json) |
| Cloud Run E5b | 1200 | 143655 | 135251 | Cold | [summary.json](results/cloudrun-gpu/e5b/20261203T181328Z-ad410d8c/summary.json) |

Cloud Run kept the GPU instance through the 600 s gap, so E5's second burst was warm. E5b used a 1200 s gap to force a cold second burst.

Throughput on one warm L4 (Qwen2.5-1.5B, eager, 128 max tokens):

| Concurrency | Jobs | p50 (ms) | p95 (ms) | Tokens/s |
|---:|---:|---:|---:|---:|
| 1 | 32 | 21089 | 37337 | 49.5 |
| 4 | 32 | 6570 | 11358 | 169.6 |
| 16 | 64 | 3138 | 5223 | 574.4 |
| 32 | 128 | 3015 | 5289 | 934.2 |

Source: [throughput.csv](results/cloudrun-gpu/e7/20261203T035303Z-9a9d3b06/throughput.csv)

## Design decisions and tradeoffs

- **Redis Streams over lists.** Consumer groups keep a pending list per message, so a crashed worker's job can be found and reclaimed. A list pop loses the job if the worker dies after popping.
- **KEDA lagCount over CPU metrics.** Queue lag is the signal that exists when there are zero workers. CPU usage of zero pods cannot wake anything.
- **Scale to zero is the wrong choice for tight-latency chat.** A cold L4 took over a minute to first token even in the best setup. It fits async and batch work; interactive traffic needs a warm floor of at least one replica.
- **Eager mode trades graph optimizations for boot time.** `--enforce-eager` skips torch.compile and CUDA graph capture, which lowered the median cold start for every weight source measured here. The non-eager throughput run failed its checks, so the decode-speed cost was not measured.
- **Baked image vs storage volume.** Baking weights into a 16.3 GB image was the fastest Cloud Run setup, but every model change means a new image. A Cloud Storage volume keeps one image for many models and was slower.

## Run it locally in 5 commands

Requirements: Rust (stable), [uv](https://docs.astral.sh/uv/), Docker (or Colima), kind, kubectl, helm.

```bash
make build      # cargo build --workspace
make test       # fmt, clippy -D warnings, cargo test, pytest
make up-compose # docker compose stack: gateway, worker, Redis
make up         # kind cluster with KEDA, Redis, gateway and worker
make down       # delete the kind cluster
```

Submit a job and read it back:

```bash
curl -s -X POST localhost:8080/v1/jobs -H 'content-type: application/json' \
  -d '{"messages":[{"role":"user","content":"Say hi"}],"max_tokens":32}'
curl -s 'localhost:8080/v1/jobs/<job_id>?wait=30'
```

## Limits and future work

- CARC GPU runs (vLLM under Slurm) were prepared but not run; all GPU results come from Cloud Run L4.
- The GKE cron warm replica variant was not run.
- GKE GPU scale from zero needs a paid account, so the GKE results are CPU only.
- The cause of the 4 stalled jobs in the first Cloud Run chaos run is not proven; the rerun after the timeout fix had none.
- Redis integration tests run in CI against a Redis 7 service; locally they skip unless `REDIS_TEST_URL` points at a test database.
- GKE E5 warm latency reflects queueing of 50 jobs on at most 2 workers, not single-request latency.
- Image streaming was turned on live for the GKE worker pool, outside Terraform, between the E2a and E2b runs.
- Each variant has 3 to 5 valid runs, so differences are not tested for significance.

## Repo map

| Folder | Contents |
|---|---|
| `crates/` | Rust workspace: `common`, `gateway`, `worker` |
| `tools/` | Python load, chaos, cold-start and Cloud Run benchmark tools, with tests |
| `deploy/` | Kustomize base and overlays (kind, GKE), KEDA pin, Cloud Run image builds |
| `infra/` | Terraform for the GKE cluster |
| `observability/` | Prometheus Helm values, ServiceMonitors and a Grafana dashboard |
| `carc/` | CARC Slurm runbook and scripts (not run) |
| `results/` | Raw run data; each run folder has `settings.json` |
| `docs/` | Architecture, results method, number index, blog post |

Further reading: [docs/results.md](docs/results.md) (method, all tables, exclusions) · [docs/numbers.md](docs/numbers.md) (every number with its source) · [docs/blog.md](docs/blog.md) (write-up)

## License

MIT
