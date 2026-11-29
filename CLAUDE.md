# scale-to-zero-inference

Async LLM inference that costs nothing when idle: a Rust gateway queues jobs in Redis Streams, KEDA scales model workers 0 to N, no job is lost, and cold start is measured and reduced.

- `docs/ARCHITECTURE.md` is the source of truth. If anything conflicts with it, it wins.
- `PROGRESS.md` is the task queue. `docs/PROMPTS.md` holds the build prompts (P-RULES, P0 to P9, P8b) verbatim.
- `RUN_ME.md` lists actions only the owner can do (GCP, CARC, money). Read it before touching a gated task.

## The $0 rule (non-negotiable, from ARCHITECTURE section 0)

1. Google Cloud stays on the Free Trial. Never upgrade. Trial accounts are not billed; when credits end or 90 days pass, resources stop, not charge.
2. No GPUs on Google Cloud. GKE runs CPU nodes and a small CPU model only.
3. All GPU work runs on USC CARC Discovery (free).
4. Everything else is free software: Rust, kind, KEDA, Redis, Ollama, Colima or Docker Desktop (personal), public GitHub repo and Actions, Hugging Face downloads.
5. Trial credits end about Dec 17. All GKE work is finished and destroyed by Dec 15.

Claude never runs `terraform apply`, `terraform destroy`, any `gcloud ... create/delete`, billing commands, `ssh`, or `sudo`. Those go in `RUN_ME.md` for the owner. `.claude/settings.json` denies them.

## Guardrails (from ARCHITECTURE section 4)

Google Cloud
1. Never upgrade the trial. Never change a payment method. If a console flow asks to upgrade, stop.
2. Check Billing > Credits every evening; log remaining credit in the PROGRESS.md trial credit log.
3. One zonal Standard cluster only (free tier covers one zonal cluster fee; compute uses trial credit).
4. Nodes: system pool 1x e2-standard-2; worker pool e2-standard-4, autoscaling min 0 max 2. Check IAM & Admin > Quotas first.
5. Scale the worker pool to 0 and pause experiments overnight. `terraform destroy` by Dec 15, then confirm no VMs, disks, load balancers or images remain.
6. Prefer NodePort or `kubectl port-forward` over a cloud load balancer.

CARC
1. Request 1 GPU, short `--time`, cancel idle jobs (`scancel`).
2. Pull images and weights on the login or transfer node into `/project` or `/scratch1`, never inside GPU jobs.
3. Follow CARC rules for services inside jobs; check docs or ask CARC support before the optional Slurm scaler.

Other
1. Colima is free; Docker Desktop is free for personal use.
2. Public repo keeps GitHub Actions free.
3. Real limits are time (CARC queue) and Claude usage. Keep sessions focused on one phase.

## Commands

| Command | Does |
|---|---|
| `make build` | `cargo build --workspace` |
| `make test` | `cargo fmt --check`, `cargo clippy --workspace --all-targets -- -D warnings`, `cargo test --workspace`, `pytest` |
| `make up` / `make down` | local kind cluster with KEDA, Redis, gateway, worker (Phase 2+) |
| `make up-compose` / `make down-compose` | docker compose stack (Phase 1) |

Green means `make test` exits 0 with zero clippy warnings and zero failed tests. Integration tests that need Redis use only `REDIS_TEST_URL` (default `redis://127.0.0.1:6379/15`) and `FLUSHDB` only that database. They skip on database 0, on a URL equal to `REDIS_URL`, or when the default URL is unreachable; an explicit but unreachable `REDIS_TEST_URL` fails. CI sets it.

## Conventions

Rust
- Edition 2021, workspace in `Cargo.toml`, crates in `crates/`.
- `cargo clippy -D warnings` must pass. No `unwrap()`/`expect()` outside tests.
- Logs via `tracing` only (no `println!` except the version banner). Errors: `thiserror` in libraries (`common`), `anyhow` in binaries.

Python (`tools/`)
- Type hints on every function. Tests with `pytest` under `tools/tests/`.
- Inject time and randomness (`clock=`, `rng=`, `--seed`) so runs are reproducible.

Results
- Never edit anything under `results/` by hand. Never overwrite a results folder; each run gets a new `<run_id>`.
- Every run writes `settings.json` (git SHA, env, backend, model, image digest, KEDA settings, seed) next to raw CSVs.
- Never invent numbers. Any number in README, docs or resume text must come from a file in `results/`.

Commits and docs
- One commit per task, message `T<id>: <summary>`. Author is the repo owner only; no AI attribution lines.
- No em dashes in docs. Use commas, colons or parentheses.
- Never print, log or commit secrets. Never read `.env` files.
- If a fact about a tool (KEDA, Ollama, vLLM, GKE, Terraform, Apptainer, Slurm) is uncertain, check official docs or `--help` and note what was checked in the task notes.

## Session scope

- One phase per session. Run it with `/next <phase>`, or one task at a time with `/next`.
- Stop at the end of the phase. Never continue into the next phase without the owner saying so.

## Autonomy rules (within the current phase)

1. Execute tasks in PROGRESS.md order. Never skip past a `[GATE]`.
2. Free local tools may be installed with Homebrew if missing (colima, kind, kubectl, helm, docker CLI, cargo-zigbuild, shellcheck, terraform). No sudo. Check before installing.
3. Pre-approved: create the public GitHub repo `ANUVIK2401/scale-to-zero-inference` with `gh`, push commits, run local Docker/kind/KEDA/Redis/Ollama, pull `qwen2.5:0.5b`.
4. A task that fails 3 attempts becomes `[BLOCKED]` with the exact error and what was tried; continue with the next task that does not depend on it.
5. `make test` must be green before every commit.
6. Updates to the owner are short and numbered: task done, check result, next task.

## GATES (stop, write the owner's steps in RUN_ME.md, wait)

- **G1 Google Cloud:** anything that touches GCP (Phase 5). Prepare Terraform; run `terraform plan` only if credentials already work; never apply. Exact commands go in RUN_ME.md.
- **G2 CARC:** anything needing ssh, VPN or Duo (Phase 4). Prepare scripts and a dry run; the owner runs them.
- **G3 Money, sudo, deleting files outside this repo, or any billing change:** always stop.
- **G4 End of each phase:** print a 5-line summary and stop. The owner starts the next phase.

## Do not touch

- `.sfk/` (ignored by git; never modify or delete anything inside it).
- `docs/ARCHITECTURE.md` content, unless the owner asks.

## How to resume

Read `PROGRESS.md`, run `/status`, then `/next <phase>` for the current phase (or `/next` for one task).
