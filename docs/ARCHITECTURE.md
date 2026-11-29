# Scale-to-Zero LLM Inference Platform: MASTER PLAN ($0 version)

Owner: Anuvik Thota | Repo: `github.com/ANUVIK2401/scale-to-zero-inference` | Start: Nov 28, 2026 | Version 2 (Nov 28, 20:00 PT)
Replaces on resume: Real-Time Graph Fraud Detection
**This file is the single source of truth. Put it in the repo as `docs/ARCHITECTURE.md`. If anything conflicts with it, this file wins.**

---

## 0. Goal and the $0 rule

**Goal:** async LLM inference that costs nothing when idle. A Rust gateway queues jobs in Redis Streams, KEDA scales model workers from 0 to N, no job is ever lost, and every second of cold start is measured and then reduced.

**The $0 rule (non-negotiable):**
1. Google Cloud stays on the **Free Trial**. Never click Upgrade. Trial accounts are not billed; when credits run out or 90 days pass, resources are stopped, not charged.
2. **No GPUs on Google Cloud** (the trial blocks them anyway). GKE runs **CPU nodes + a small CPU model** only.
3. **All GPU work runs on USC CARC Discovery** (free for USC grad students with advisor approval).
4. Everything else is free software: Rust, kind, KEDA, Redis, Ollama, Colima or Docker Desktop (personal), public GitHub repo + Actions, Hugging Face downloads.
5. Trial credits end about **Dec 17**. All GKE work is finished and destroyed by **Dec 15**.

**Done means these numbers exist, measured, in `results/`:**
1. GKE cold start from 0 nodes to first token, by phase (node provisioning, image pull, model load), 5 runs
2. GKE cold start after each optimization (before vs after)
3. CARC GPU: vLLM model-load time by storage tier, and throughput with the Rust worker on a real GPU
4. Jobs lost under pod kills, forced scale-down and node deletion (target 0), plus duplicate completions
5. p50 / p95 job latency, warm vs cold, under burst-idle-burst traffic
6. Computed (not billed) GPU cost: measured busy GPU-time vs an always-on GPU, at a cited list price

---

## 1. Locked decisions

| Area | Decision | Why |
|---|---|---|
| Gateway | Rust: axum + tokio + redis crate | Hot path, async, backpressure |
| Worker sidecar | Rust: tokio + reqwest + redis crate | Long-running consumer, clean shutdown |
| Model backend interface | Any OpenAI-compatible server; health path configurable | Same worker on Ollama, sim, vLLM |
| Backend: local | Ollama `qwen2.5:0.5b` or llm-d-inference-sim | $0, fast iteration |
| Backend: GKE (CPU) | Ollama `qwen2.5:0.5b` in the worker pod | Fits CPU nodes, real model load |
| Backend: CARC (GPU) | vLLM, Qwen3-8B-AWQ (or smaller if GPU memory is small) | Real GPU serving numbers |
| Queue | Redis 7+ Streams, one consumer group | Ack + reclaim = no lost jobs; KEDA lag scaling needs Redis 7+ |
| Pod autoscaling | KEDA `redis-streams` trigger, `lagCount` mode | Only Redis Streams mode that scales to 0 |
| Node autoscaling | GKE cluster autoscaler, CPU worker pool min 0 | Zero worker nodes when idle |
| Tooling | Python: profiler, load tests, chaos, analysis | Fast to write |
| IaC | Terraform (GKE) + Kustomize overlays (local, gke) | Reproducible, easy destroy |

---

## 2. Architecture

```text
                 POST /v1/jobs (202 + job_id)
client ───────────────► Rust gateway ──XADD──► Redis Stream "jobs"
   ▲                        │                     │  consumer group "workers"
   │ GET /v1/jobs/{id}      │ HGET job:{id}       ▼
   └────────────────────────┘           Rust worker sidecar (per worker pod / Slurm job)
                                          │ XREADGROUP -> mark running
                                          │ POST BACKEND_URL/v1/chat/completions (stream)
                                          │ write result -> status=done (Lua, idempotent)
                                          │ XACK
                                          ▼
                     model backend in same pod: Ollama (local, GKE) | vLLM (CARC GPU)

KEDA ScaledObject (redis-streams, lagCount) -> worker Deployment 0..N
GKE cluster autoscaler -> CPU worker node pool 0..N
Prometheus <- /metrics (gateway, worker, backend) ; Grafana dashboards
Cold-start profiler <- Redis timestamps + Kubernetes events
```

### 2.1 Components

1. **gateway** (Rust, Deployment on system pool, always on)
   - Validates request, assigns `job_id` (UUIDv7), writes `job:{id}` hash, XADD to `jobs`
   - Admission control: 429 if backlog > `MAX_QUEUE`
   - Idempotency: `Idempotency-Key` header -> `SET idem:{key} {job_id} NX EX 86400`
   - `/metrics`, `/healthz`
2. **worker** (Rust sidecar next to the model backend)
   - Waits for `BACKEND_URL` + `BACKEND_HEALTH_PATH` (vLLM `/health`, Ollama `/`) before reading jobs; records `backend_ready_at`
   - XREADGROUP (BLOCK), up to `WORKER_CONCURRENCY` jobs in flight
   - Streams from the backend to capture `first_token_at`
   - Completes idempotently (Lua), then XACK
   - Reclaimer: XAUTOCLAIM entries idle > `VISIBILITY_TIMEOUT`; `attempts+1`; after `MAX_ATTEMPTS` -> `jobs:dlq`, status `dead`
   - SIGTERM / `/drain`: stop reading, finish in-flight, ack, exit
3. **model backend** (Ollama or vLLM container in the same pod or Slurm job)
4. **redis** (StatefulSet, `redis:7`, AOF on)
5. **KEDA** (Helm `kedacore/keda`, pinned chart version)
6. **observability**: kube-prometheus-stack + Grafana (local and GKE, small resource requests)
7. **tools/** (Python): `measure_cold_start.py`, `load_test.py`, `chaos.py`, `analyze.py`

### 2.2 Redis data model

| Key | Type | Contents | TTL |
|---|---|---|---|
| `jobs` | Stream | `job_id`, `enqueued_at` | trimmed with MAXLEN ~ |
| `jobs:dlq` | Stream | `job_id`, `reason`, `attempts` | none |
| `job:{id}` | Hash | `status`, `payload` (JSON), `created_at`, `enqueued_at`, `claimed_at`, `first_token_at`, `finished_at`, `attempts`, `worker`, `output`, `prompt_tokens`, `completion_tokens`, `error` | 24 h |
| `idem:{key}` | String | `job_id` | 24 h |
| `worker:{id}` | Hash | `started_at`, `backend_ready_at`, `last_heartbeat`, `env` (local, gke, carc) | 1 h |

Consumer group `workers`: `XGROUP CREATE jobs workers $ MKSTREAM` at gateway startup (ignore BUSYGROUP).

### 2.3 Job state machine

```text
queued -> running -> done
            |  \-> failed (backend 4xx, bad input; no retry)
            \-> queued (reclaimed after VISIBILITY_TIMEOUT, attempts+1)
                 \-> dead (attempts > MAX_ATTEMPTS, copied to jobs:dlq)
```

**Delivery guarantee:** at-least-once delivery + idempotent completion = effectively-once results. Completion Lua script sets `done` only if not already `done` and returns won/lost. Losers increment `duplicate_completions_total`.

### 2.4 Gateway API

| Method | Path | Behavior |
|---|---|---|
| POST | `/v1/jobs` | `{messages, max_tokens, temperature, model?}` -> `202 {job_id, status_url}`; 429 when backlog full |
| GET | `/v1/jobs/{id}` | `{status, output?, timings, attempts}` |
| GET | `/v1/jobs/{id}?wait=30` | long-poll up to 30 s |
| POST | `/v1/chat/completions` | OpenAI-compatible; waits up to `SYNC_TIMEOUT`, else `202` + `Location` |
| GET | `/metrics`, `/healthz` | Prometheus, liveness |

### 2.5 Scaling configuration

```yaml
apiVersion: keda.sh/v1alpha1
kind: ScaledObject
metadata: { name: worker }
spec:
  scaleTargetRef: { name: worker }
  minReplicaCount: 0
  maxReplicaCount: 3
  pollingInterval: 5
  cooldownPeriod: 300          # must exceed the longest expected job; tune in E3
  triggers:
    - type: redis-streams
      metadata:
        addressFromEnv: REDIS_ADDR
        stream: jobs
        consumerGroup: workers
        lagCount: "8"            # jobs per replica target; tune
        activationLagCount: "0"  # verify semantics for the pinned KEDA version
    # E2 optimization: warm replica during a busy window
    # - type: cron
    #   metadata: { timezone: America/Los_Angeles, start: "0 9 * * 1-5", end: "0 18 * * 1-5", desiredReplicas: "1" }
```

**Known risk to test, not assume (E3):** `lagCount` counts jobs not yet delivered. After a worker has read every job, lag is 0 while jobs still run, so KEDA could scale to 0 mid-job after `cooldownPeriod`. Mitigations, all measured:
1. `cooldownPeriod` > longest job
2. Drain on SIGTERM + `terminationGracePeriodSeconds` > longest job
3. Reclaimer guarantees no loss if a pod dies
4. Low `WORKER_PREFETCH` so undelivered lag stays visible

### 2.6 Pod spec essentials

**GKE overlay (CPU):**
- `nodeSelector: pool=workers`, toleration for taint `workload=llm:NoSchedule` so only workers land on the scalable pool
- ollama container: `OLLAMA_NUM_PARALLEL` set, readiness on `/`, CPU/memory requests sized so 1 pod = 1 node (forces node scale-up, which is what we measure)
- worker container: `preStop` -> `/drain`, `terminationGracePeriodSeconds: 360`
- Model weights: baseline = `ollama pull` at container start; optimizations in E2

**CARC (no Kubernetes):** Slurm job runs redis, gateway, worker and vLLM on one GPU node (see P8).

### 2.7 Metrics (names are the contract)

| Metric | Source | Type |
|---|---|---|
| `gateway_jobs_submitted_total`, `gateway_jobs_rejected_total` | gateway | counter |
| `gateway_http_request_seconds` | gateway | histogram |
| `queue_lag`, `queue_pending` | gateway poller (XINFO GROUPS) | gauge |
| `worker_jobs_completed_total{status}` | worker | counter |
| `worker_job_seconds`, `worker_ttft_seconds` | worker | histogram |
| `worker_reclaimed_total`, `worker_dlq_total`, `duplicate_completions_total` | worker | counter |
| `worker_backend_ready_seconds` (container start -> backend healthy) | worker | gauge |
| backend built-in metrics (vLLM) | backend | scrape |

### 2.8 Cold-start phases (profiler output per run)

| # | Phase | Source |
|---|---|---|
| T0 | job enqueued | `job:{id}.enqueued_at` |
| T1 | KEDA scales Deployment 0 -> 1 | Deployment/HPA event |
| T2 | pod created; FailedScheduling (no worker node) | pod events |
| T3 | cluster autoscaler TriggeredScaleUp | pod event |
| T4 | node Ready | node condition transition time |
| T5 | image pulled (Pulled event includes duration) | pod events |
| T6 | containers started | pod status |
| T7 | backend healthy and model loaded | `worker:{id}.backend_ready_at` |
| T8 | first token | `job:{id}.first_token_at` |
| T9 | job done | `job:{id}.finished_at` |

Report: node provisioning = T4-T2, image pull = T5, model load = T7-T6, total = T8-T0.

---

## 3. Environments

| Env | Where | Backend | Proves | Cost |
|---|---|---|---|---|
| L: local | Mac M4, kind (Colima or Docker Desktop), KEDA, Redis | Ollama or sim | Correctness, scale 0 <-> N, no lost jobs | $0 |
| G: GKE trial | us-central1 zonal Standard cluster, CPU only | Ollama `qwen2.5:0.5b` | Real node scale-from-zero, image pull, model load, chaos with node deletion | Trial credit only |
| C: CARC | USC Discovery, Slurm, Apptainer, 1 GPU | vLLM | Real GPU model load by storage tier, throughput, Rust worker on GPU, optional Slurm scale-from-zero | $0 |

**Honest framing for README and interviews:** GKE proves the full scale-to-zero cycle on CPU nodes. CARC proves GPU serving and GPU model-load. They are reported as separate measurements, never combined into one invented number.

---

## 4. $0 guardrails

**Google Cloud**
1. Never upgrade the trial. Never add a payment method change. If a console flow asks to upgrade, stop.
2. Check Billing > Credits every evening; note remaining credit in PROGRESS.md.
3. Cluster: one **zonal Standard** cluster (the free tier covers one zonal or Autopilot cluster fee per month; compute still uses trial credit).
4. Nodes: system pool 1x `e2-standard-2`; worker pool `e2-standard-4`, autoscaling min 0 max 2. Check IAM & Admin > Quotas first; the trial may limit products to prevent abuse.
5. Scale the worker pool to 0 and pause experiments overnight. Destroy everything with `terraform destroy` by **Dec 15**, then confirm no VMs, disks, load balancers or images remain.
6. Prefer NodePort or `kubectl port-forward` over a cloud load balancer.

**CARC**
1. Request 1 GPU, short `--time`, and cancel idle jobs (`scancel`).
2. Pull images and weights on the login or transfer node into `/project` or `/scratch1`, not inside GPU jobs.
3. Follow CARC rules for running services inside jobs (Redis, gateway); check docs or ask CARC support before the optional Slurm scaler.

**Other**
1. Colima is free; Docker Desktop is free for personal use.
2. Public repo keeps GitHub Actions free.
3. Real limits are time (CARC queue) and Claude usage on the Pro plan. Keep sessions focused on one phase.

---

## 5. Repo layout

```text
scale-to-zero-inference/
├── Cargo.toml                    # workspace
├── crates/
│   ├── common/                   # job types, redis keys, state machine, Lua scripts, config
│   ├── gateway/                  # axum service
│   ├── worker/                   # consumer, reclaimer, drain
│   └── slurm-scaler/             # OPTIONAL (E7): submits/cancels Slurm GPU jobs from queue lag
├── deploy/
│   ├── base/                     # redis, gateway, worker+backend Deployment (replicas 0), ScaledObject
│   ├── overlays/local/           # kind, sim or Ollama backend
│   └── overlays/gke/             # CPU worker pool selector, taint toleration, Ollama
├── infra/gke/                    # Terraform: zonal cluster, system pool, worker pool 0..2, Artifact Registry
├── carc/                         # sbatch scripts, setup scripts, run_on_carc.md
├── tools/                        # measure_cold_start.py, load_test.py, chaos.py, analyze.py
├── observability/                # Grafana dashboards JSON, Prometheus rules
├── results/<env>/<experiment>/<run_id>/   # raw CSV + settings.json, never edited by hand
├── docs/ARCHITECTURE.md          # this file
├── PROGRESS.md                   # phase checklist, decisions, open issues, remaining trial credit
├── Makefile                      # make up / test / load / chaos / coldstart / down
└── .github/workflows/ci.yml      # fmt, clippy, cargo test, pytest
```

---

## 6. Experiments

| ID | Question | Method | Env | Output |
|---|---|---|---|---|
| E1 | How long is a cold start, by phase? | Worker pool at 0 nodes, submit 1 job, profile. 5 runs | G (L for dry runs) | `results/gke/e1/` |
| E1-C | How long does a GPU model load take? | Start vLLM cold, time to `/health` and first token. 3 runs per tier | C | `results/carc/e1c/` |
| E2 | Which optimization cuts cold start most? | Repeat E1 for: (a) model baked into the image vs pulled at start, (b) smaller image / GKE image streaming if available on trial, (c) cron warm replica. On CARC: weights on `/project` vs `/scratch1` vs node-local `/tmp` | G, C | `results/gke/e2/<variant>/`, `results/carc/e2c/` |
| E3 | Do we ever lose or duplicate jobs? | 200-job bursts while killing worker pods, forcing scale-down, deleting a worker node (GKE), restarting Redis | L, G | `results/*/e3/` |
| E4 | What would scale-to-zero save on GPUs? | Busy GPU-seconds from CARC runs + traffic profile from E5 vs an always-on GPU, at a cited L4 list price. Label as computed | C + calc | `results/calc/e4/` |
| E5 | Latency warm vs cold | `load_test.py` burst-idle-burst; p50/p95 per phase | L, G, C | `results/*/e5/` |
| E6 (optional) | Rust vs Python gateway overhead | Same API in FastAPI; same RPS; compare added p99 | L | `results/local/e6/` |
| E7 (optional) | GPU scale-from-zero on Slurm | Rust `slurm-scaler` submits a GPU worker job when lag > 0; job exits after idle timeout; measure queue wait + model load + first token | C | `results/carc/e7/` |

Every run writes `settings.json` (git SHA, env, backend, model, image digest, KEDA settings, seed) next to raw CSVs. Never overwrite a results folder.

---

## 7. Phase plan

| Phase | Dates | Work | Prompts | Exit criteria |
|---|---|---|---|---|
| 0 | Nov 28 (tonight) | Repo bootstrap; CARC login check (`noderes -c -g`, `noderes -f -g`); confirm GCP is still on trial and note remaining credit + expiry date | P-RULES, P0 | Repo on GitHub, CI green, CARC GPU types noted |
| 1 | Nov 29 to Dec 1 | Rust common + gateway + worker with docker compose against Ollama on the Mac | P1, P2 | `cargo test` green; 100 jobs done end to end; 0 lost |
| 2 | Dec 2 to 4 | kind + KEDA + Redis; scale 0 <-> N; E3 locally | P3, P4 | Scales 0 -> N -> 0; E3 local: 0 lost |
| 3 | Dec 5 to 6 | Prometheus/Grafana; profiler; load test | P5 | Dashboards live; profiler prints phases on kind |
| 4 | Dec 7 to 10 | CARC: vLLM + Rust worker on GPU; E1-C, E2 (storage tiers), E5 on GPU; optional E7 | P8, P8b | `results/carc/` filled |
| 5 | Dec 8 to 14 | GKE trial (CPU): Terraform, worker pool 0..2, E1, E2, E3, E5 | P6, P7 | All GKE results captured; dashboards recorded |
| 6 | Dec 15 | `terraform destroy`; verify nothing remains; final credit check | P7 step 7 | Console shows no resources |
| 7 | Dec 16 to 20 | E4 calc, README, diagram, results tables, write-up, resume swap | P9 | Resume PDF one page, no widow lines |

Phases 4 and 5 overlap on purpose: submit CARC jobs, then work on GKE while they wait in the queue.

---

## 8. Build prompts (paste into a Claude Code session on your Mac, in order)

### P-RULES (paste at the start of every session)

```text
You are working in ~/scale-to-zero-inference. Before doing anything:
1. Read docs/ARCHITECTURE.md and PROGRESS.md fully. They are the source of truth.
2. Work only on the phase I name. Do not start the next phase.
$0 RULE (hard):
- Never upgrade the Google Cloud trial, never request GPUs on Google Cloud, never create resources outside the plan.
- Ask me before every `terraform apply`, `gcloud ... create`, or anything that uses cloud credit; show what it creates first.
Rules:
- Never invent numbers. Any number in README, results or resume text must come from a file in results/.
- Every change keeps `make test` green (cargo fmt --check, cargo clippy -D warnings, cargo test, pytest).
- Small commits with clear messages. Update PROGRESS.md at the end (done, decisions, open issues, remaining trial credit if checked).
- Never print, log or commit secrets. Ask before anything destructive or that needs sudo.
- If a fact about a tool (KEDA, Ollama, vLLM, GKE, Terraform, Apptainer, Slurm flags) is uncertain, check official docs or `--help` instead of guessing, and note what you checked.
- Keep updates short and numbered. No em dashes in docs.
```

### P0: Bootstrap (tonight)

```text
Phase 0. Create the repo skeleton for docs/ARCHITECTURE.md (I will place the plan file there).
1. Create ~/scale-to-zero-inference with the exact layout in section 5 (skip crates/slurm-scaler for now). git init, MIT license, .gitignore for Rust, Python, Terraform state, results/**/*.tmp.
2. Cargo workspace with crates common, gateway, worker (binaries build and print version). Edition 2021. Deps: tokio, axum, redis (tokio-comp, streams, aio), serde, serde_json, uuid (v7), tracing, tracing-subscriber, metrics, metrics-exporter-prometheus, reqwest (json, stream), tokio-util, anyhow, thiserror.
3. tools/ as a Python package with pyproject (pytest, requests, redis, kubernetes, pandas). Empty modules with docstrings.
4. Makefile targets: build, test, fmt, lint, up-compose, down-compose (stubs ok).
5. docker-compose.yml: redis:7 with AOF; placeholder services.
6. .github/workflows/ci.yml: cargo fmt --check, clippy -D warnings, cargo test, pytest; Redis 7 service container.
7. PROGRESS.md with the phase table from section 7 as checkboxes, plus a "Trial credit log" table.
8. Check that Colima or Docker Desktop is installed; if neither, tell me the free install command (Colima via Homebrew) and wait.
9. Ask me before creating the GitHub repo; then create it public as ANUVIK2401/scale-to-zero-inference and push.
Acceptance: `make test` passes locally and in CI.
```

### P1: Common crate + gateway

```text
Phase 1a. Implement crates/common and crates/gateway per sections 2.2 to 2.4.
common:
1. Job, JobStatus, JobPayload, Timings types (serde). Redis key helpers. Config from env (REDIS_URL, MAX_QUEUE, SYNC_TIMEOUT, etc.).
2. Lua script for idempotent completion (set done only if not done; return won/lost).
3. ensure_group(): XGROUP CREATE jobs workers $ MKSTREAM, ignore BUSYGROUP.
gateway (axum):
4. POST /v1/jobs: validate, UUIDv7, HSET job hash (status queued, ms timestamps), XADD jobs, 202 with job_id and status_url.
5. Idempotency-Key support via SET NX EX.
6. Admission control: if lag+pending > MAX_QUEUE return 429 with Retry-After.
7. GET /v1/jobs/{id} with optional ?wait=N long-poll (poll every 200 ms, cap 30 s).
8. POST /v1/chat/completions: submit, wait up to SYNC_TIMEOUT, return OpenAI-shaped body or 202 + Location.
9. /metrics (section 2.7 names) and /healthz. Background task polling XINFO GROUPS every 2 s for queue_lag and queue_pending.
10. Graceful shutdown on SIGTERM.
Tests: unit tests for validation and state transitions; integration tests against REDIS_URL (skip if unset) for submit, idempotency, 429, long-poll.
Acceptance: make test green; curl examples in README dev section.
```

### P2: Worker sidecar

```text
Phase 1b. Implement crates/worker per sections 2.1 and 2.3.
1. Config: BACKEND_URL, BACKEND_HEALTH_PATH (vLLM "/health", Ollama "/"), MODEL, WORKER_CONCURRENCY, WORKER_PREFETCH, VISIBILITY_TIMEOUT_MS, MAX_ATTEMPTS, DRAIN_TIMEOUT, WORKER_ENV (local|gke|carc).
2. Startup: register worker:{id}; poll backend health until OK; for Ollama also confirm the model is present (check Ollama API docs); record backend_ready_at; export worker_backend_ready_seconds.
3. Consumer loop: XREADGROUP GROUP workers <id> COUNT WORKER_PREFETCH BLOCK 5000 STREAMS jobs >. Up to WORKER_CONCURRENCY in flight (tokio semaphore).
4. Per job: HSET running, claimed_at, worker, attempts; call BACKEND_URL/v1/chat/completions with stream=true (verify Ollama's OpenAI-compatible streaming format in its docs); record first_token_at on first content delta; on finish run completion Lua, then XACK. 4xx -> failed + XACK. 5xx/timeouts -> leave unacked for reclaim.
5. Reclaimer every 15 s: XAUTOCLAIM jobs workers <id> VISIBILITY_TIMEOUT_MS 0-0 COUNT 50; attempts+1; if attempts > MAX_ATTEMPTS: XADD jobs:dlq, mark dead, XACK.
6. Heartbeat every 5 s. SIGTERM and /drain: stop reading, wait for in-flight (bounded by DRAIN_TIMEOUT), exit 0.
7. Metrics per section 2.7.
8. docker-compose: gateway + worker + backend. Default backend: Ollama on the Mac host (http://host.docker.internal:11434). Option: llm-d-inference-sim (check its README for image and flags).
Tests: integration tests with a fake OpenAI streaming server covering success, 4xx, 5xx -> reclaim, duplicate completion, DLQ after MAX_ATTEMPTS, drain on SIGTERM.
Acceptance: `make up-compose`, submit 100 jobs; all done; 0 lost; duplicates reported.
```

### P3: Local Kubernetes + KEDA

```text
Phase 2a. Local Kubernetes on my Mac ($0).
1. Ensure Colima (or Docker Desktop) is running with enough memory for kind + Ollama; tell me the command if not. Create a kind cluster from deploy/kind.yaml.
2. Install KEDA via Helm (kedacore/keda, pin a chart version) in namespace keda. Verify CRDs. Record the version in PROGRESS.md.
3. deploy/base: redis StatefulSet (redis:7, AOF), gateway Deployment + Service, worker Deployment (replicas 0) with backend + worker sidecar, preStop -> /drain, terminationGracePeriodSeconds from config, ScaledObject per section 2.5.
4. deploy/overlays/local: backend = llm-d-inference-sim (fast) with an option for in-cluster Ollama qwen2.5:0.5b; NodePort or port-forward for the gateway.
5. Build linux/arm64 images and load into kind.
6. make up / make down.
Acceptance: idle -> worker replicas 0. Submit 50 jobs -> scales to >=1 within pollingInterval; all done; after cooldown -> 0. Save events and a timeline to results/local/smoke/<run_id>/.
```

### P4: Chaos tests (E3, local)

```text
Phase 2b. tools/chaos.py and E3 on kind.
1. load_test.py --burst N --seed S submits jobs and records ids.
2. chaos.py scenarios: (a) kill a random worker pod every 20 s during a 200-job burst, (b) force scale-down mid-burst (patch ScaledObject maxReplicaCount to 0 for 30 s, then restore), (c) restart the Redis pod once (AOF on).
3. After each scenario wait until all jobs are terminal; report lost, done, failed, dead, duplicate_completions.
4. Write results/local/e3/<scenario>/<run_id>/ with settings.json and CSV.
5. Test the known risk in section 2.5: long jobs with a short cooldown. Record whether KEDA scales to 0 mid-job and whether reclaim recovers. Document the mitigation that worked.
Acceptance: scenario x outcome table in PROGRESS.md. Any lost job is a bug to fix before moving on.
```

### P5: Observability + cold-start profiler + load test

```text
Phase 3.
1. Install kube-prometheus-stack locally with small resource requests; ServiceMonitors for gateway, worker, backend.
2. Grafana dashboard JSON in observability/: queue lag/pending, replicas desired vs ready, nodes in worker pool, job latency p50/p95, TTFT, reclaimed, DLQ, duplicates, backend ready seconds.
3. tools/measure_cold_start.py per section 2.8: ensure replicas = 0 (and on GKE worker-pool nodes = 0), submit one job, watch Kubernetes events (deployment, pods, nodes) and Redis timestamps, save the phase table. Must work on kind (node phases empty) and GKE.
4. tools/load_test.py: burst-idle-burst with seed, per-job CSV. tools/analyze.py: p50/p95 warm vs cold, replica-seconds and node-seconds from metrics.
Acceptance: 3 local profiler runs saved under results/local/e1/.
```

### P6: GKE on the free trial (CPU only)

```text
Phase 5a. GKE on the Google Cloud FREE TRIAL. $0 rule applies: no upgrade, no GPUs.
1. Confirm with `gcloud billing accounts list` and the console that the account is still a Free Trial; record remaining credit and expiry in PROGRESS.md. Check IAM & Admin > Quotas for CPUs in us-central1 and tell me the limits.
2. infra/gke Terraform: one zonal Standard cluster in us-central1; system pool 1x e2-standard-2; worker pool e2-standard-4 with autoscaling min 0 max 2, label pool=workers, taint workload=llm:NoSchedule; Artifact Registry repo. No GPUs, no load balancer. Check current Terraform google provider docs for field names.
3. Show me `terraform plan` and the resources it creates. Wait for my yes before `terraform apply`.
4. Build linux/amd64 images (gateway, worker, and an Ollama image variant with qwen2.5:0.5b baked in for E2) with docker buildx; push to Artifact Registry.
5. Install KEDA (same pinned version) and kube-prometheus-stack (small); deploy overlays/gke with Ollama backend; access via kubectl port-forward.
6. Smoke test: one job from zero worker nodes. Confirm the worker pool returns to 0 nodes after cooldown + autoscaler scale-down; record how long node removal takes.
Acceptance: results/gke/smoke/<run_id>/ with event timeline; worker-pool nodes = 0 when idle.
```

### P7: GKE experiments (E1, E2, E3, E5) and teardown

```text
Phase 5b. Experiments on the GKE trial cluster. Before each experiment, estimate node-hours and tell me; wait for my yes.
1. E1 baseline: 5 cold starts from 0 worker nodes, model pulled at container start. Save phase tables.
2. E2 variants, 5 cold starts each, one change at a time: (a) model baked into the image, (b) smaller image, or GKE image streaming if it works on this trial account (check docs; skip if it needs paid features), (c) cron warm replica window.
3. E3 on GKE: chaos scenarios a and b, plus delete one worker node mid-burst (gcloud compute instances delete on the node VM; ask me first).
4. E5: burst-idle-burst latency warm vs cold.
5. After each session: scale worker pool to 0, confirm 0 worker nodes, log remaining credit.
6. Every experiment folder gets settings.json, raw CSV, summary.md from analyze.py.
7. TEARDOWN by Dec 15: terraform destroy; then list and delete any leftover disks, images in Artifact Registry, and firewall rules created by the cluster; confirm the console shows no Compute Engine or GKE resources. Record in PROGRESS.md.
```

### P8: CARC GPU runs (E1-C, E2 storage tiers, E5 on GPU)

```text
Phase 4. Prepare everything for USC CARC Discovery. I run ssh/sbatch myself (USC VPN + Duo).
1. carc/run_on_carc.md: connect over USC VPN; check GPUs with `noderes -c -g` and `noderes -f -g`; choose V100 or newer (not P100/K40; confirm the minimum compute capability for the pinned vLLM version); check `module avail apptainer`; find my Slurm account for --account.
2. carc/setup_login_node.sh: on the login or transfer node, pull the pinned vLLM image to a .sif with Apptainer into /project or /scratch1; download model weights (Qwen3-8B-AWQ, or a smaller model if the GPU has under 24 GB) to /project and /scratch1.
3. Build gateway and worker as static Linux x86_64 binaries (musl target via cargo-zigbuild or cross on my Mac) so they run on CARC without installs. Provide a static redis-server option or an Apptainer redis:7 image.
4. carc/vllm_e2e.sbatch: --partition=gpu, --gres=gpu:<type>:1, --time=01:00:00, --account placeholder. Starts redis, gateway, worker (BACKEND_HEALTH_PATH=/health, WORKER_ENV=carc), vLLM via `apptainer run --nv` on localhost; runs load_test.py (200 jobs, fixed seed); records backend_ready and GPU busy seconds; writes results/carc/e5/<jobid>/.
5. carc/model_load.sbatch: for each tier (/project, /scratch1, node-local /tmp copied at job start, and copy time recorded), start vLLM cold 3 times, record time to /health and first token; results/carc/e1c/<jobid>/ and e2c/.
6. Fail fast with clear messages if a module, path or GPU is missing. Add a --dry-run that prints commands.
Acceptance: shellcheck passes; dry-run prints the full flow; results copy back with scp via hpc-transfer1.usc.edu.
```

### P8b (optional): Slurm scale-from-zero (E7)

```text
Optional. Only after I confirm CARC allows running Redis/gateway inside a CPU job that GPU jobs can reach.
1. crates/slurm-scaler: polls queue lag every 5 s; when lag > 0 and no GPU worker job is running or pending, runs `sbatch carc/gpu_worker.sbatch`; never more than MAX_JOBS.
2. carc/gpu_worker.sbatch: starts vLLM + worker; worker exits after IDLE_TIMEOUT with no jobs, so the GPU is released (scale to zero).
3. Measure: enqueue -> Slurm job start (queue wait) -> backend ready -> first token, 3 runs; results/carc/e7/.
4. Document that queue wait depends on cluster load and report the range, not a single number.
```

### P9: E4 calc, README, results, resume

```text
Phase 7. Write-up. Use only numbers from results/. For each number, record its source file in docs/numbers.md.
1. E4: compute GPU cost from measured busy GPU-seconds (CARC runs + E5 traffic profile) vs an always-on GPU, using the current Google Cloud L4 list price (cite URL and date). Label it "computed, not billed".
2. README: problem, mermaid architecture diagram, run locally in 5 commands, results tables (GKE CPU cold start by phase, optimizations, chaos, latency, CARC GPU tables, E4), tradeoffs (cost vs latency; scale-to-zero is wrong for tight-TTFT chat), honest framing from section 3, known limits, next steps.
3. docs/results.md: methodology (env, backend, model, image digests, seeds, run counts, median and max).
4. docs/blog.md: 600-word post.
5. Two resume bullets, max 2 lines each, numbers bold, starting verbs "Designed" and "Profiled", no em dashes, only measured values:
   - Designed a scale-to-zero LLM platform on GKE with KEDA, a Rust (Tokio, Axum) gateway and Redis Streams, scaling workers 0->[N] with [0] of [M] jobs lost under pod and node kills.
   - Profiled cold start across node provisioning, image pull and model load, reducing it from [A] s to [B] s, and validated vLLM serving on [GPU type] GPUs on USC CARC.
6. Print the list of every number used with its source file so I can verify.
```

---

## 9. Resume entry (replaces Real-Time Graph Fraud Detection)

**Scale-to-Zero LLM Inference Platform | GitHub**
- Designed a scale-to-zero LLM platform on **GKE** with **KEDA**, a **Rust** (**Tokio**, **Axum**) gateway and **Redis Streams**, scaling workers 0→**[N]** with **0** of **[M]** jobs lost under pod and node kills.
- Profiled cold start across node provisioning, image pull and model load, reducing it from **[A] s** to **[B] s**, and validated **vLLM** serving on **[GPU type]** GPUs on USC CARC.

Rules: 2 bullets, numbers only from `results/`, add Rust, KEDA, Redis to Technical Skills only after building with them, check the PDF for widow lines. Never claim GPU scale-from-zero on GKE (it was not run).

---

## 10. Interview talking points

1. Streams over lists: ack + reclaim gives at-least-once; idempotent completion gives effectively-once results.
2. Why `lagCount`: the only KEDA Redis Streams mode that scales to 0; the mid-job risk and how you handled it (with your E3 numbers).
3. Cold start anatomy with your numbers, and which fix moved which phase.
4. GPU side: model-load time by storage tier on CARC, and why weights placement matters more on GPUs.
5. When scale-to-zero is wrong: interactive chat with tight TTFT SLOs; use a warm floor or an always-on pool.
6. Why the project ran at $0: CPU scale-to-zero on a trial cluster, GPU work on a university cluster, cost savings computed from measured GPU time.

---

## 11. Risks and fallbacks

| Risk | Fallback |
|---|---|
| Trial blocks or limits GKE resources | Shrink to e2-standard-2 workers, max 1; if still blocked, run E1/E3 node-level tests on kind and state it in README |
| Credits expire before runs finish | Prioritize E1 baseline + one E2 variant + E3 node deletion; destroy by Dec 15 |
| CARC queue wait is long | Submit early; overlap with GKE work; use `debug` partition for short tests if it has GPUs |
| CARC GPU too small for 8B | Use a smaller model (e.g., Qwen2.5-1.5B/3B) and state it |
| Rust slows you by more than 3 days | Keep gateway in Rust; write worker in Python with the same Redis contract |
| Ollama OpenAI-compat streaming differs from vLLM | Worker abstracts backend; verify both with the fake-server tests |
| KEDA semantics differ by version | Pin chart version; read that version's redis-streams page |

---

## 12. Verify before relying on (not confirmed in this plan)

1. Trial quotas for CPUs in us-central1 and any GKE limits on this account
2. Whether GKE image streaming works on a trial account
3. Terraform google provider field names for node pool taints, labels, autoscaling
4. Ollama OpenAI-compatible streaming format and model-presence check
5. vLLM minimum GPU compute capability for the pinned version
6. Apptainer module name on CARC, compute-node internet access, and rules for services inside jobs
7. `activationLagCount` behavior for the pinned KEDA version
8. Current L4 list price (only for the E4 calculation)

## Sources for facts in this plan

- Google Cloud Free Trial terms (no billing during trial, resources stopped, no GPUs, GKE allowed, one free zonal cluster fee, charges after upgrade): https://docs.cloud.google.com/free/docs/free-cloud-features
- KEDA Redis Streams scaler (lagCount is the only mode that scales to 0, Redis 7+): https://keda.sh/docs/2.18/scalers/redis-streams/
- CARC GPU usage (gpu partition, noderes commands): https://carc.usc.edu/user-guides/advanced-hpc-programming/gpu-programming
- CARC Discovery access (free for grad students with advisor approval): https://www.carc.usc.edu/about/services
- CARC access and transfer nodes: https://jonmay.github.io/USC-CS662/assets/files/carc_guide.pdf
- llm-d-inference-sim: https://github.com/llm-d/llm-d-inference-sim