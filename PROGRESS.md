# PROGRESS: task queue

Source of truth: `docs/ARCHITECTURE.md` (sections 7 and 8). Prompts: `docs/PROMPTS.md`.
Status: `[ ]` todo, `[x]` done, `[BLOCKED]` failed 3 attempts (see notes), `[GATE]` needs the owner (see RUN_ME.md).
Rule: work top to bottom. Never pass a `[GATE]` that a later task depends on.

## Phase 0: Bootstrap (Nov 28)
Exit: repo on GitHub, CI green, CARC GPU types noted.

| ID | Goal | Prompt | Acceptance check | Status | Notes |
|---|---|---|---|---|---|
| T0.0 | Scaffolding for autonomous execution (CLAUDE.md, PROGRESS.md, PROMPTS.md, commands, settings) | setup | `git log --oneline -1` shows T0.0 | [x] | settings.json deny syntax to verify with /permissions |
| T0.1 | git init, MIT LICENSE, .gitignore (Rust, Python, Terraform state, `results/**/*.tmp`), section 5 directory layout | P0.1 | `ls crates deploy/base deploy/overlays/local deploy/overlays/gke infra/gke carc tools observability results` succeeds | [x] | LAYOUT_OK; empty dirs hold .gitkeep |
| T0.2 | Cargo workspace with common, gateway, worker; binaries print version; P0.2 deps | P0.2 | `cargo run -q -p gateway -- --version` and same for worker print a version | [x] | gateway 0.1.0 / worker 0.1.0; redis 1.2, axum 0.8, reqwest 0.13 (no TLS), resolver 3 MSRV 1.87 |
| T0.3 | tools/ Python package with pyproject (pytest, requests, redis, kubernetes, pandas), empty modules with docstrings | P0.3 | `cd tools && uv run pytest -q` exits 0 | [x] | 4 passed; uv virtual project, uv.lock committed |
| T0.4 | Makefile: build, test, fmt, lint, up-compose, down-compose | P0.4 | `make test` exits 0 | [x] | make test exit=0; SDKROOT pinned in .cargo/config.toml (force=false) |
| T0.5 | docker-compose.yml: redis:7 with AOF, placeholder services | P0.5 | `docker compose config -q` exits 0 | [x] | COMPOSE_OK; gateway/worker services land in T1.18 instead of placeholders |
| T0.6 | CI workflow: fmt, clippy -D warnings, cargo test, pytest, Redis 7 service | P0.6 | `.github/workflows/ci.yml` parses (`python3 -c "import yaml..."`) | [x] | CI_YAML_OK; REDIS_URL set for integration tests |
| T0.7 | Container runtime available (Docker Desktop or Colima) | P0.8 | `docker info` succeeds | [x] | Docker Desktop 29.9.2 up: 10 CPU, 7.7 GiB VM; colima not needed |
| T0.8 | Create public repo ANUVIK2401/scale-to-zero-inference, push | P0.9 | `gh repo view ANUVIK2401/scale-to-zero-inference` works | [x] | 2026-12-04: repo public, pushes and PRs #1 to #5 merged |
| T0.9 | CI green on GitHub | P0 accept | `gh run list -L1` shows success | [x] | 2026-12-04: CI green on main after PR #5 (`gh run list`) |
| T0.10 | CARC login check: `noderes -c -g`, `noderes -f -g`; note GPU types | P0 / phase 0 | GPU types recorded in Decisions | dropped | 2026-12-04: dropped: GPU results come from Cloud Run L4 |
| T0.11 | Confirm GCP still on Free Trial; note remaining credit and expiry | P0 / phase 0 | Row in Trial credit log | [GATE] | G1 |
| T0.12 | Switch to phase-by-phase execution (/next <phase>, one phase per session) | owner request | `/next` doc and CLAUDE.md session scope updated | [x] | next.md: no arg = 1 task, /next <phase> = that phase only; CLAUDE.md: one phase per session |

## Phase 1: Rust common, gateway, worker on docker compose (Nov 29 to Dec 1)
Exit: `cargo test` green; 100 jobs done end to end; 0 lost.

| ID | Goal | Prompt | Acceptance check | Status | Notes |
|---|---|---|---|---|---|
| T1.1 | common: Job, JobStatus, JobPayload, Timings types (serde) and state transitions | P1.1 | `cargo test -p common` covers transitions | [x] | 4 unit tests: transitions, round trip, validation boundaries, defaults |
| T1.2 | common: Redis key helpers and Config from env (REDIS_URL, MAX_QUEUE, SYNC_TIMEOUT, ...) | P1.1 | unit tests for defaults and parse errors pass | [x] | tests: key formats, defaults, empty override, parse error |
| T1.3 | common: completion Lua script (won/lost) and `ensure_group()` (ignore BUSYGROUP) | P1.2, P1.3 | Redis integration test: second completion returns lost | [x] | 3 Redis integration tests (idempotent group, won/lost, missing hash); helper panics if REDIS_URL set but down |
| T1.4 | gateway: POST /v1/jobs (validate, UUIDv7, HSET, XADD, 202) | P1.4 | integration test: job hash status=queued, stream entry exists | [x] | test submit_writes_hash_and_stream_entry (status queued, TTL, Location); invalid payload 400 |
| T1.5 | gateway: Idempotency-Key via SET NX EX 86400 | P1.5 | integration test: same key returns same job_id | [x] | test idempotency_key_returns_same_job (xlen 2 for 3 posts; 200-char key 400) |
| T1.6 | gateway: admission control 429 + Retry-After when lag+pending > MAX_QUEUE | P1.6 | integration test with MAX_QUEUE=1 gets 429 | [x] | test backlog_over_max_queue_is_429 (3rd submit with lag 2 > 1); admission reads XINFO per request, nil lag falls back to XLEN |
| T1.7 | gateway: GET /v1/jobs/{id} with ?wait=N long-poll (200 ms, cap 30 s) | P1.7 | integration test: wait returns once status flips | [x] | test long_poll_returns_when_job_finishes (returns on done, under 5 s with wait=10); 404 for unknown id |
| T1.8 | gateway: POST /v1/chat/completions (sync up to SYNC_TIMEOUT, else 202 + Location) | P1.8 | integration test for both branches | [x] | test chat_completions_sync_and_timeout (200 OpenAI body; 202 + Location with no worker); stream=true rejected 400 |
| T1.9 | gateway: /metrics (section 2.7 names), /healthz, XINFO GROUPS poller every 2 s | P1.9 | test: /metrics contains `gateway_jobs_submitted_total` and `queue_lag` | [x] | test metrics_and_healthz; histogram labels path/method/status |
| T1.10 | gateway: graceful shutdown on SIGTERM; README dev section with curl examples | P1.10 | `make test` green; README has curl block | [x] | SIGTERM on real binary: "shutdown signal received" then "gateway stopped", exit; README dev section with curl |
| T1.11 | worker: config (BACKEND_URL, BACKEND_HEALTH_PATH, MODEL, concurrency, prefetch, visibility, attempts, drain, env) | P2.1 | unit tests for config parse | [x] | unit tests defaults/vllm/validation; added BACKEND_KIND (ollama|vllm|sim), REQUEST_TIMEOUT, RECLAIM_INTERVAL_MS, WORKER_ID, LISTEN_ADDR |
| T1.12 | worker: register worker:{id}, wait for backend health, Ollama model-presence check, backend_ready_at | P2.2 | integration test against fake server | [x] | health poll 500 ms; Ollama model check via /api/tags (verified locally on Ollama 0.17.7); backend_ready_at asserted in test |
| T1.13 | worker: consumer loop (XREADGROUP COUNT PREFETCH BLOCK 5000) with semaphore | P2.3 | integration test: N jobs consumed | [x] | dedicated blocking connection (redis crate default response timeout is 500 ms, BLOCK is 5000); permits not held during the read |
| T1.14 | worker: per-job streaming call, first_token_at, completion Lua, XACK; 4xx failed; 5xx left unacked | P2.4 | fake-server tests: success, 4xx, 5xx | [x] | tests: success (output, usage, first_token_at >= claimed_at), 400 -> failed + acked, 500 -> left pending |
| T1.15 | worker: reclaimer XAUTOCLAIM, attempts+1, DLQ after MAX_ATTEMPTS | P2.5 | tests: 5xx job reclaimed; DLQ after max attempts | [x] | tests: 500 then ok -> done with attempts 2; always 503 with MAX_ATTEMPTS=2 -> dead, 1 DLQ entry, attempts 2, 0 pending. Bug found+fixed: permits held during XREADGROUP starved the reclaimer |
| T1.16 | worker: heartbeat 5 s, SIGTERM and /drain bounded by DRAIN_TIMEOUT | P2.6 | test: drain finishes in-flight then exits | [x] | test: cancel while job running, run() returns only after it is done, 0 pending. Drain can wait up to BLOCK (5 s) for the current read |
| T1.17 | worker: metrics per section 2.7; duplicate completion test | P2.7 | test: duplicate_completions_total increments | [x] | test: slow job reclaimed mid-flight -> done=1, duplicates == reclaimed; counters mirrored in Stats for tests |
| T1.18 | Dockerfiles + compose: gateway + worker + backend (Ollama on host, sim option) | P2.8 | `make up-compose` brings stack healthy | [x] | make up-compose: redis/gateway/worker running; real Ollama job done in ~1.1 s; SIGTERM drained; sim v1.2.0 verified (/health, SSE, durations need units). Integration tests use a separate Redis on DB 15 |
| T1.19 | Minimal submit script; 100 jobs end to end, 0 lost, duplicates reported | P2 accept | `results/local/phase1/<run_id>/` shows 100 done, 0 lost | [x] | See `results/local/phase1/20261129T063604Z-ce4f350d/outcome.json`. Per-job timings and duplicate counter scrapes are in the same run. Compose Redis stays on the private network. |
| T1.20 | Use the SDK from the selected Xcode installation | overnight | Fresh host linker invocation succeeds | [x] | The pinned SDK directory disappeared after the local Xcode update. Cargo now uses the selected toolchain. |
| T1.21 | Guard a reclaimed job against reopening after completion | overnight | A stale attempt cannot overwrite or recreate the job hash | [x] | Atomic Redis claim, tested with a dedicated Redis container on DB 15. |

## Phase 2: kind + KEDA + Redis; scale 0 to N; E3 locally (Dec 2 to 4)
Exit: scales 0 to N to 0; E3 local: 0 lost.

| ID | Goal | Prompt | Acceptance check | Status | Notes |
|---|---|---|---|---|---|
| T2.1 | deploy/kind.yaml and kind cluster up | P3.1 | `kubectl get nodes` Ready | [x] | Node Ready in `results/local/setup/20261129T064212Z-5086e66a/nodes.txt`. |
| T2.2 | KEDA via Helm, pinned chart, namespace keda; version recorded | P3.2 | `kubectl get crd scaledobjects.keda.sh` | [x] | Chart and app pinned to `2.18.3`. See `results/local/setup/20261129T064212Z-5086e66a/settings.json` and the established CRD in `results/local/setup/20261129T064212Z-5086e66a/up.log`. |
| T2.3 | deploy/base: redis StatefulSet, gateway Deployment+Service, worker Deployment (replicas 0), ScaledObject | P3.3 | `kubectl kustomize deploy/base` renders | [x] | Base rendered. Redis persists its AOF on a PVC and the worker has a preStop drain. |
| T2.4 | deploy/overlays/local with the simulator and loopback NodePort | P3.4 | `kubectl kustomize deploy/overlays/local` renders | [x] | Local overlay rendered and deployed. Uses the simulator with small requests and a loopback NodePort. |
| T2.5 | linux/arm64 images built and loaded into kind | P3.5 | `docker exec <node> crictl images` lists them | [x] | Host platform and node image checks in `results/local/setup/20261129T064212Z-5086e66a/app-images.txt` and `results/local/setup/20261129T064212Z-5086e66a/node-images.txt`. |
| T2.6 | `make up` / `make down` | P3.6 | `make up` then pods Ready; `make down` deletes cluster | [x] | Removal and recreation captured in `results/local/setup/20261129T064040Z-38652f5d/down.log` and `results/local/setup/20261129T064212Z-5086e66a/up.log`. |
| T2.7 | Smoke: idle 0, 50 jobs scale to >=1, all done, back to 0; save events/timeline | P3 accept | `results/local/smoke/<run_id>/` exists with timeline | [x] | Idle, activation, terminal jobs, and return to idle in `results/local/smoke/20261129T064354Z-70dc6f24/outcome.json`. |
| T2.8 | load_test.py --burst N --seed S records ids | P4.1 | pytest for id recording; run on kind | [x] | Seeded kind burst and accepted IDs recorded in `results/local/load/20261129T064421Z-62453752/accepted.csv`. |
| T2.9 | chaos.py (a): kill random worker pod every 20 s during 200-job burst | P4.2a | results/local/e3/kill/<run_id>/, 0 lost | [x] | Timed worker deletions and job outcomes in `results/local/e3/kill/20261129T064431Z-af8c4036/outcome.json`. |
| T2.10 | chaos.py (b) holds workers at zero mid-burst using the KEDA pause annotation | P4.2b | results/local/e3/scaledown/<run_id>/, 0 lost | [x] | Forced zero with KEDA's pause annotation. Hold and resume timestamps are in `results/local/e3/scaledown/20261129T064603Z-2048ffc7/actions.json`. |
| T2.11 | chaos.py (c): restart Redis pod once (AOF) | P4.2c | results/local/e3/redis/<run_id>/, 0 lost | [x] | Dedicated read connection now reconnects. Redis pod replacement and completions on surviving workers are in `results/local/e3/redis/20261129T064719Z-f5ecf743/outcome.json`. |
| T2.12 | Known risk: long jobs + short cooldown; record mid-job scale-to-0 and reclaim | P4.5 | results/local/e3/longjob/<run_id>/ + mitigation noted | [x] | Lag-only scale-down interrupted the job. The pending trigger woke workers and reclaimed the same ID, then protected a fresh long job. See `results/local/e3/longjob/20261129T064832Z-a21b664b/outcome.json`. |
| T2.13 | E3 scenario x outcome table in PROGRESS.md (from results files) | P4 accept | table below filled | [x] | Measured outcomes linked in the table below. |

## Phase 3: Observability, profiler, load test (Dec 5 to 6)
Exit: dashboards live; profiler prints phases on kind.

| ID | Goal | Prompt | Acceptance check | Status | Notes |
|---|---|---|---|---|---|
| T3.1 | kube-prometheus-stack locally with small requests | P5.1 | Prometheus pod Ready | [x] | Prometheus is Ready. `results/local/observability/20261129T065042Z-5e7cc3db/pods-ready.txt`. |
| T3.2 | ServiceMonitors for gateway, worker, backend | P5.1 | targets up in Prometheus | [x] | Gateway, worker, and backend scrapes were up. `results/local/observability/20261129T065042Z-5e7cc3db/prometheus-targets.json`. |
| T3.3 | Grafana dashboard JSON in observability/ | P5.2 | JSON loads; panels listed in P5.2 present | [x] | Grafana loaded the matching panel queries. `results/local/observability/20261129T065042Z-5e7cc3db/grafana-dashboard.json`. |
| T3.4 | tools/measure_cold_start.py per section 2.8 (kind and GKE) | P5.3 | pytest on phase math; prints table on kind | [x] | Phase math and timing correlation are tested, and the profiler printed the phase table on kind. |
| T3.5 | load_test.py burst-idle-burst with seed, per-job CSV | P5.4 | pytest; CSV written | [x] | Warm and cold bursts passed and preserved their job IDs. `results/local/e5/20261129T065419Z-93958811/outcome.json`. |
| T3.6 | analyze.py: p50/p95 warm vs cold, replica-seconds, node-seconds | P5.4 | pytest on fixture CSV | [x] | Latency percentiles and sampled capacity. `results/local/e5/20261129T065419Z-93958811/summary.json`. |
| T3.7 | 3 local profiler runs | P5 accept | 3 dirs under results/local/e1/ | [x] | Accepted profiles are linked in the overnight report. The stale activation profile is preserved separately. |
| T3.8 | Build gateway and worker with buildx for linux/amd64 | W1 | Both local image platforms inspected | [x] | `results/local/images/20261129T065633Z-ec7812d2/images.txt`. |
| T3.9 | Verify local tests and line coverage | W1 | make test and coverage evidence | [x] | `results/local/verification/20261129T065726Z-230ad76f`. |
| T3.10 | Write the overnight report and leave kind running | W1 | Local handoff is committed | [x] | `docs/overnight_report.md`. |

## Phase 4: CARC GPU (Dec 7 to 10)
Exit: results/carc/ filled.

Status (2026-12-02): scripts, static binaries, collector and runbook are on branch prep/carc. CARC job history (from docs/carc_report.md and the owner's Nov 29 notes):

| Job ID | Name | Partition | Submitted / moved | Last known state | Reason |
|---|---|---|---|---|---|
| 15093487 | model_load | debug (gpu:a40:1) | submitted 2026-11-29 10:42 PST | PENDING | ReqNodeNotAvail, UnavailableNodes:d05-[41-42] |
| 15093488 | vllm_e2e | debug (gpu:a40:1) | submitted 2026-11-29 10:42 PST | PENDING | Dependency (afterany:15093487) |
| 15107186 | model_load | gpu (A40) | moved from debug 2026-11-29 17:47 | not verified | owner-reported resubmission |
| 15107187 | vllm_e2e | gpu (A40) | moved from debug 2026-11-29 17:47 | not verified | owner-reported resubmission |

2026-12-01: `carc` alias failed to resolve and `carc-xfer` needed Duo (see docs/carc_report.md). 2026-12-02: `sacct` check not run (ssh not permitted in this session), so CARC was recorded as unreachable. No job was cancelled.

CARC state: runbook ready, not yet run. No benchmark results exist under results/carc/ (only setup/ evidence). The project is finished on GKE results; CARC GPU runs are optional.

| ID | Goal | Prompt | Acceptance check | Status | Notes |
|---|---|---|---|---|---|
| T4.1 | carc/run_on_carc.md (VPN, noderes, GPU choice, apptainer module, account) | P8.1 | file exists, commands checked against CARC docs | [ ] | |
| T4.2 | carc/setup_login_node.sh (vLLM .sif, weights to /project and /scratch1) | P8.2 | `shellcheck` passes; `--dry-run` prints flow | [ ] | |
| T4.3 | Static x86_64 musl gateway and worker (cargo-zigbuild); redis option | P8.3 | `file` shows static x86-64 ELF | [ ] | |
| T4.4 | carc/vllm_e2e.sbatch | P8.4 | shellcheck; `--dry-run` prints flow | [ ] | |
| T4.5 | carc/model_load.sbatch (storage tiers, 3 cold starts each) | P8.5 | shellcheck; `--dry-run` prints flow | [ ] | |
| T4.6 | Fail-fast checks and full dry run of all CARC scripts | P8.6 | dry run output saved in task notes | [ ] | |
| T4.7 | Owner runs setup + sbatch on CARC, copies results back | P8 accept | results/carc/e1c, e2c, e5 exist | dropped | 2026-12-04: dropped: GPU results come from Cloud Run L4 |
| T4.8 | Owner confirms CARC allows Redis/gateway in a CPU job reachable by GPU jobs | P8b pre | answer in Decisions | dropped | 2026-12-04: dropped: GPU results come from Cloud Run L4 |
| T4.9 | crates/slurm-scaler + carc/gpu_worker.sbatch | P8b.1-2 | `make test` green | dropped | 2026-12-04: dropped: GPU results come from Cloud Run L4 |
| T4.10 | Owner runs E7, 3 runs | P8b.3-4 | results/carc/e7/ | dropped | 2026-12-04: dropped: GPU results come from Cloud Run L4 |

## Phase 5: GKE trial, CPU only (Dec 8 to 14)
Exit: all GKE results captured; dashboards recorded.

| ID | Goal | Prompt | Acceptance check | Status | Notes |
|---|---|---|---|---|---|
| T5.1 | Owner confirms Free Trial, credit, expiry, us-central1 CPU quotas | P6.1 | Trial credit log row; quotas in Decisions | [GATE] | G1 |
| T5.2 | infra/gke Terraform (zonal cluster, system pool, worker pool 0..2 with label+taint, Artifact Registry; no GPU, no LB) | P6.2 | `terraform fmt -check` and `terraform validate` pass | [x] | 2026-12-04: used by the T5.6 smoke and the E1 to E5 GKE runs |
| T5.3 | deploy/overlays/gke (nodeSelector, toleration, Ollama, preStop, grace 360) | P2.6 / P6.5 | `kubectl kustomize deploy/overlays/gke` renders | [x] | 2026-12-04: used by the T5.6 smoke and the E1 to E5 GKE runs |
| T5.4 | Dockerfile for Ollama with qwen2.5:0.5b baked in; amd64 buildx targets in Makefile (no push) | P6.4 | `make images-amd64` builds locally | [x] | 2026-12-04: used by the T5.6 smoke and the E1 to E5 GKE runs |
| T5.5 | `terraform plan` (only if credentials already work) and RUN_ME.md apply steps | P6.3 | plan output saved or gate noted | [x] | 2026-12-04: used by the T5.6 smoke and the E1 to E5 GKE runs |
| T5.6 | Owner: apply, push images, install KEDA + prom, deploy, smoke from 0 nodes | P6.4-6 | results/gke/smoke/<run_id>/ | [x] | Smoke passed 2026-11-29: `results/gke/smoke/20261129T194847Z-8b70283c/` (enqueue to first token 184366 ms, node provisioning 62000 ms, image pull 91424 ms, model load 18495 ms). Worker node gone 440 s after job finish (126 s after pods gone), see `scale-down-summary.json`. Image digests: `results/gke/images/93de1c8d6449-20261129193412/images.json`. Run `20261129T194741Z-7187afc3` is INVALID (127.0.0.1:18080 was the local kind gateway, not GKE); kept as evidence, not counted. |
| T5.7 | E1 baseline, 5 cold starts | P7.1 | results/gke/e1/ | [x] | 5 of 5 passed 2026-11-29 (20:19Z to 20:41Z), stock Ollama image, each from 0 replicas and 0 worker nodes with node-pool autoscaling enabled. Median total 194981 ms (max 197584), median node provisioning 64000, image pull 94352, model load 15917. Reset between runs: KEDA `paused-replicas=0`, then `gcloud container clusters resize --num-nodes 0` (accepted on the autoscaled pool, 65 to 72 s to 0 nodes), recorded in each `settings.json`. Run 1 started from the autoscaler's earlier scale-down. |
| T5.8 | E2 variants (baked model, image streaming, cron warm) | P7.2 | results/gke/e2/<variant>/ | dropped | 2026-12-04: E2a, E2b-stock and E2b-baked recorded in [the GKE cold-start comparison](results/gke/e2/summary.md). E2c (cron warm) dropped: GPU results come from Cloud Run L4 |
| T5.9 | E3 on GKE incl. node deletion | P7.3 | results/gke/e3/ | [x] | GKE outcomes and actions below. See [GKE numbers](docs/numbers.md#e3-worker-failures). |
| T5.10 | E5 burst-idle-burst warm vs cold | P7.4 | results/gke/e5/ | [x] | `results/gke/e5/20261129T222421Z-021af08b/summary.json` records warm and cold latency. Worker pool reset and final check in `results/gke/e5/20261129T222421Z-021af08b/final-capacity.csv`. |

## Phase 6: Teardown (Dec 15)

| ID | Goal | Prompt | Acceptance check | Status | Notes |
|---|---|---|---|---|---|
| T6.1 | terraform destroy; delete leftover disks, images, firewall rules; console empty | P7.7 | owner confirms no resources | [x] | 2026-12-04: GKE destroyed; `gcloud container clusters list`, `compute instances list` and `compute disks list` return nothing. Cloud Run teardown: [proof.txt](results/cloudrun-gpu/teardown/20261203T194207Z-373b5d40/proof.txt) |

## Phase 7: Write-up (Dec 16 to 20)

| ID | Goal | Prompt | Acceptance check | Status | Notes |
|---|---|---|---|---|---|
| T7.1 | E4 computed GPU cost (cited L4 price, URL and date) | P9.1 | results/calc/e4/ | [x] | Cloud Run L4 E4, computed, not billed: [docs/results.md](docs/results.md#cloud-run-cost) |
| T7.2 | README (diagram, 5-command local run, results tables, tradeoffs, limits) | P9.2 | every number traced in docs/numbers.md | [x] | 2026-12-04: README rewritten; numbers traced in docs/numbers.md |
| T7.3 | docs/results.md methodology | P9.3 | file exists | [x] | [docs/results.md](docs/results.md) |
| T7.4 | docs/blog.md 600 words | P9.4 | `wc -w` about 600 | [x] | [docs/blog.md](docs/blog.md) |
| T7.5 | Two resume bullets from measured values; print number list | P9.5-6 | numbers list printed with sources | [x] | 2026-12-04: resume findings printed with sources in the final cleanup session |

## E3 outcomes (filled only from results/ files)

| Env | Scenario | Jobs | Done | Failed | Dead | Lost | Duplicates | Source |
|---|---|---|---|---|---|---|---|---|
| local | kill | 200 | 200 | 0 | 0 | 0 | 0 | `results/local/e3/kill/20261129T064431Z-af8c4036/outcome.json` |
| local | scaledown | 200 | 200 | 0 | 0 | 0 | 0 | `results/local/e3/scaledown/20261129T064603Z-2048ffc7/outcome.json` |
| local | redis | 200 | 200 | 0 | 0 | 0 | 0 | `results/local/e3/redis/20261129T064719Z-f5ecf743/outcome.json` |
| local | longjob | 2 | 2 | 0 | 0 | 0 | 0 | `results/local/e3/longjob/20261129T064832Z-a21b664b/outcome.json` |

### GKE

| Scenario | Jobs | Lost | Done | Failed | Dead | Duplicates | Unresolved | Outcome |
|---|---|---|---|---|---|---|---|---|
| kill | 200 | 0 | 200 | 0 | 0 | 0 | 0 | [outcome.json](results/gke/e3/kill/20261129T213512Z-e316b3d2/outcome.json) |
| scaledown | 200 | 0 | 200 | 0 | 0 | 0 | 0 | [outcome.json](results/gke/e3/scaledown/20261129T215402Z-bde4c773/outcome.json) |
| node-delete | 200 | 0 | 200 | 0 | 0 | 0 | 0 | [outcome.json](results/gke/e3/node-delete/20261129T220907Z-3c7a9f4d/outcome.json) |

## Trial credit log

| Date | Remaining credit | Expiry | Checked by | Notes |
|---|---|---|---|---|
| 2026-12-04 | $286.18 | 2026-12-18 | owner | Project complete; GKE and Cloud Run torn down |

## Decisions

| Date | Decision | Why |
|---|---|---|
| 2026-11-28 | Task queue derived from ARCHITECTURE sections 7 and 8 | single source of truth |
| 2026-11-28 | Pin SDKROOT to Xcode MacOSX15.5.sdk in .cargo/config.toml [env] (force=false) | CLT default SDK 27.2 .tbd files break clang 17 ld ("unknown architecture arm64e.x1-macos"); Xcode SDK 15.5 links |
| 2026-11-28 | T1.4 to T1.9 landed in one commit | handlers share api.rs/store.rs; splitting would create commits that do not build alone |
| 2026-11-28 | Gateway uses redis ConnectionManager | auto-reconnect needed for the Redis restart chaos scenario (E3c) |
| 2026-11-28 | attempts = number of starts (HINCRBY at claim); reclaimer dead-letters when attempts >= MAX_ATTEMPTS | gives exactly MAX_ATTEMPTS tries, tested |
| 2026-11-28 | Worker always sends its configured MODEL; client `model` is ignored | one worker pool serves one model |
| 2026-11-29 | Enabled GKE Image streaming on `s2z-gke` pool `workers` for E2b | Live `gcfsConfig.enabled` is `true`. This is config drift from Terraform. `terraform destroy` still removes the managed pool. [Pool config](results/gke/e2/streaming-stock/20261129T232426Z-88201867/pool-config.json) |

## Open issues

- 2026-11-29 Trial credit: no Trial credit log row yet (billing console is owner-only). The owner adds the remaining credit from Billing > Overview.

## Closed issues

- 2026-12-02 CARC GPU runs not completed. Closed 2026-12-04: dropped, GPU results come from Cloud Run L4. E4 was computed for Cloud Run instead (computed, not billed).
- 2026-11-29 GKE smoke port-forward collision with local kind on 18080. Closed: `tools/gke_run.md` uses `--address 127.0.0.1` and port 28080.
- 2026-11-29 E1 vs E2a: the baked image cut model load by 8502 ms at the median but added 6279 ms of image pull (3.78 GB versus 3.39 GB compressed), so the median total fell only 8825 ms (4.5%), inside E1's own 183216 to 197584 ms spread. E2a run `20261129T210019Z-b067301c` was slow in node provisioning (81000 ms) and image pull (114433 ms), which sets the E2a max. n=5 per arm, so no significance claim. `tools/analyze.py` reads warm/cold burst CSVs, not phase tables, so `tools/summarize_cold_start.py` produced the per-phase comparison. Runs were driven by `tools/gke_trials.sh`. Closed: recorded in docs/results.md.
