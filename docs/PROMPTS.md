# Build prompts

Copied verbatim from docs/ARCHITECTURE.md section 8. Each heading lists the PROGRESS.md task IDs it maps to.


### P-RULES (paste at the start of every session)

Maps to: every session (rules apply to all tasks)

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

Maps to: T0.1 to T0.11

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

Maps to: T1.1 to T1.10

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

Maps to: T1.11 to T1.19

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

Maps to: T2.1 to T2.7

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

Maps to: T2.8 to T2.13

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

Maps to: T3.1 to T3.7

```text
Phase 3.
1. Install kube-prometheus-stack locally with small resource requests; ServiceMonitors for gateway, worker, backend.
2. Grafana dashboard JSON in observability/: queue lag/pending, replicas desired vs ready, nodes in worker pool, job latency p50/p95, TTFT, reclaimed, DLQ, duplicates, backend ready seconds.
3. tools/measure_cold_start.py per section 2.8: ensure replicas = 0 (and on GKE worker-pool nodes = 0), submit one job, watch Kubernetes events (deployment, pods, nodes) and Redis timestamps, save the phase table. Must work on kind (node phases empty) and GKE.
4. tools/load_test.py: burst-idle-burst with seed, per-job CSV. tools/analyze.py: p50/p95 warm vs cold, replica-seconds and node-seconds from metrics.
Acceptance: 3 local profiler runs saved under results/local/e1/.
```

### P6: GKE on the free trial (CPU only)

Maps to: T5.1 to T5.6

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

Maps to: T5.7 to T5.10, T6.1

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

Maps to: T4.1 to T4.7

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

Maps to: T4.8 to T4.10

```text
Optional. Only after I confirm CARC allows running Redis/gateway inside a CPU job that GPU jobs can reach.
1. crates/slurm-scaler: polls queue lag every 5 s; when lag > 0 and no GPU worker job is running or pending, runs `sbatch carc/gpu_worker.sbatch`; never more than MAX_JOBS.
2. carc/gpu_worker.sbatch: starts vLLM + worker; worker exits after IDLE_TIMEOUT with no jobs, so the GPU is released (scale to zero).
3. Measure: enqueue -> Slurm job start (queue wait) -> backend ready -> first token, 3 runs; results/carc/e7/.
4. Document that queue wait depends on cluster load and report the range, not a single number.
```

### P9: E4 calc, README, results, resume

Maps to: T7.1 to T7.5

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
