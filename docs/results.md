# Results and methodology

All raw data is under `results/`. Every number here is indexed with its source file in [numbers.md](numbers.md).

## Environments

| Environment | Where | Backend | Model | Experiments |
|---|---|---|---|---|
| local-compose | docker compose on a laptop | Ollama | qwen2.5:0.5b | Phase 1 (2 runs of 100 jobs) |
| local-kind | kind cluster with KEDA | llm-d-inference-sim v1.2.0 (simulated tokens) | qwen2.5:0.5b (name only) | smoke, E1, E3, E5 |
| gke | GKE Standard zonal cluster, us-central1; system pool 1x e2-standard-2; worker pool e2-standard-4, autoscaling 0 to 2 | Ollama 0.30.10 | qwen2.5:0.5b | smoke, E1, E2a, E2b, E3, E5 |
| cloudrun-gpu | Cloud Run, europe-west1, 1x NVIDIA L4, 8 vCPU, 32 GiB, min 0, max 1; worker on a laptop | vLLM v0.10.2 | Qwen2.5 0.5B, 1.5B (fp16), 7B AWQ | E1, E2c, E3, E4, E5, E6, E7 |
| carc | USC CARC Discovery, A100 or A40 GPU | vLLM | Qwen3-8B-AWQ | runbook ready, not yet run |

The GKE trial ran on CPU only. The only GPU results are from Cloud Run (L4).

## Cloud Run GPU method

- Cold protocol: before each trial the driver sets manual scaling to 0, waits 15 s, switches back to `--scaling=auto` and submits the job at once. A trial is valid only when no instance existed before the job and the instance start is within 2 s of enqueue. Cloud Run sometimes starts an instance on its own after the switch; those trials are marked invalid and the driver runs until it has the target count.
- Phases come from Cloud Run logs (instance start, container start, vLLM ready) and Redis timestamps (enqueue, first token). vLLM boot steps come from its own log lines.
- Weights download from Hugging Face on every boot. Cloud Run's shared egress IP was rate limited by Hugging Face once (HTTP 429), which made vLLM exit; download time varies run to run.
- E1 ran on a worker build that still pooled idle HTTP connections; the fix landed before E2c. Valid E1 trials are unaffected because each completed.
- E4 multiplies Cloud Monitoring `billable_instance_time` by list prices (L4 $0.0001867/s, $0.000018 per vCPU-second, $0.000002 per GiB-second, fetched 2026-12-02). It is computed, not billed, and its window covers the whole session including development runs.
- E3 summary in `summary.json` reports `unresolved: 0` because the driver did not count the `running` status; `jobs.csv` shows 4 jobs running at collection stop. The driver now counts every non-terminal job as unresolved.
- Not run: E2a (GCS volume) and E2b (baked image). Creating the bucket and Artifact Registry repo is denied to the agent; commands are in RUN_ME.md.

Cloud Run exclusions (kept under `results/cloudrun-gpu/*-rejected/` with a REJECTED.txt each):

1. E1 `20261202T202826Z-5bbf64c1`, `20261202T203925Z-bfcc1649`: rollout pre-started the revision, so the job hit a warm backend.
2. E1 `20261202T205131Z-059f7c6f`: Cloud Run 429 during boot was treated as a client error. The worker now retries 429 in place.
3. E1 `20261202T210034Z-8043f6f0`, `20261202T211053Z-a0609bc8`: the worker's startup health poll or a leftover job started the instance before enqueue.
4. E1 `20261202T213330Z-4874d037`, `20261202T214250Z-69929901`: spontaneous start after the scaling switch, then a 500 that aborted the run.
5. E2c `20261202T230024Z-07404880`: slow Hugging Face download, then an expired identity token stalled the driver.
6. E2c `20261203T010115Z-9cb151df`: jobs hung on a reused idle connection after scale to zero.
7. E7 without eager, `20261203T040032Z-143e1a77`: at concurrency 1 only 21 of 32 jobs finished and the vLLM token counter went backwards (negative generated tokens), and concurrency 4 has a p95 of 990543 ms. The run is invalid and was not repeated.

## GKE images

From [results/gke/images/93de1c8d6449-20261129193412/images.json](../results/gke/images/93de1c8d6449-20261129193412/images.json), built from git SHA `93de1c8d644976f4fa89098d15e4f732e836573e`, linux/amd64.

| Image | Digest | Compressed layer bytes |
|---|---|---:|
| gateway | `sha256:ac0e8d2ab724b44a4994efa938f235b043aa976d2177ce0dfe123f4e4ab011ed` | 30767287 |
| worker | `sha256:4e6e1f2a0d4f25c591983a0c5698c35d0af0ef3c3ac2ab758f28a5bef2ea8118` | 31410999 |
| ollama (stock) | `sha256:7e34298362fef435045f930b681e4d6397ab6ba331e43b98f9b1bdfd9d34e794` | 3392767881 |
| ollama-baked | `sha256:9c8221cac2e5034003d3184a1e5b3cc7e45b0d7a729311a8ab04440112986aac` | 3777858386 |

## Seeds and settings

Every run folder has a `settings.json` with git SHA, environment, backend, model, image digests and KEDA settings. Every experiment run (smoke, E1, E2, E3, E5, load) records seed 42. One local observability capture records `seed: null`; setup, image and verification folders record no seed.

## Run counts and statistics

Cold-start tables report median and max over accepted runs. With 5 runs per GKE variant, median and max are reported instead of means or confidence intervals, and no significance claim is made.

| Experiment | Attempts | Accepted | Excluded |
|---|---:|---:|---:|
| GKE E1 (stock image) | 5 | 5 | 0 |
| GKE E2a (baked image) | 5 | 5 | 0 |
| GKE E2b-stock (stock image, image streaming) | 6 | 5 | 1 |
| GKE E2b-baked (baked image, image streaming) | 5 | 5 | 0 |
| GKE E3 (kill, scaledown, node-delete) | 3 | 3 | 0 |
| GKE E5 | 1 | 1 | 0 |
| local E1 | 4 | 3 | 1 |
| local smoke | 2 | 1 | 1 |
| GKE smoke | 2 | 1 | 1 |

Per-run timings for E1 and E2 are in [results/gke/e2/summary.md](../results/gke/e2/summary.md).

## Exclusions

1. GKE E2b-stock run `20261129T232426Z-88201867`: the node reported image import in progress and the pull fell back to a regular pull, so streaming was not confirmed. Acceptance required a GKE node event confirming streaming for the Ollama image. It recorded 193067 ms and is excluded from E2b-stock statistics.
2. Local E1 profile `20261129T065509Z-cfc80d45` (in `results/local/e1-rejected/`): an idle-wait sample from the prior run was reported as this job's activation. The profiler now rejects activation before enqueue.
3. Local smoke `20261129T064233Z-f73f296b`: job submission failed (`submission_error.json`), 0 jobs ran.
4. GKE smoke `20261129T194741Z-7187afc3`: the port-forward reached the local kind gateway, so the GKE profiler captured no worker node or phase timings.

E2b-baked run `20261129T234628Z-2b3ad3f0` reported image import in progress, then confirmed streaming before Ollama started. It was accepted and sets the E2b-baked max of 150544 ms.

## Measurement notes

- Enqueue to first token uses Redis job timestamps (`enqueued_at`, `first_token_at`).
- Phase boundaries come from Kubernetes pod and node events.
- Reported image pull sums the Kubernetes Pulled durations for the worker pod. Image streaming defers reads into container start and model load, so pull time falls and model load rises. Enqueue to first token captures both.
- Image streaming was enabled on the worker pool with gcloud during the trial, outside Terraform.
