# Results and methodology

All raw data is under `results/`. Every number here is indexed with its source file in [numbers.md](numbers.md).

## Environments

| Environment | Where | Backend | Model | Experiments |
|---|---|---|---|---|
| local-compose | docker compose on a laptop | Ollama | qwen2.5:0.5b | Phase 1 (2 runs of 100 jobs) |
| local-kind | kind cluster with KEDA | llm-d-inference-sim v1.2.0 (simulated tokens) | qwen2.5:0.5b (name only) | smoke, E1, E3, E5 |
| gke | GKE Standard zonal cluster, us-central1; system pool 1x e2-standard-2; worker pool e2-standard-4, autoscaling 0 to 2 | Ollama 0.30.10 | qwen2.5:0.5b | smoke, E1, E2a, E2b, E3, E5 |
| cloudrun-gpu | Cloud Run, europe-west1, 1x NVIDIA L4, 8 vCPU, 32 GiB, min 0, max 1; worker on a laptop | vLLM v0.10.2 | Qwen2.5 0.5B, 1.5B (fp16), 7B AWQ | E1, E2a, E2b, E2c, E3, E4, E5, E5b, E6, E7 |
| carc | USC CARC Discovery, A100 or A40 GPU | vLLM | Qwen3-8B-AWQ | runbook ready, not yet run |

The GKE trial ran on CPU only. The only GPU results are from Cloud Run (L4).

## Cloud Run GPU method

- For each cold trial, the driver sets manual scaling to zero, waits 15 s, returns to autoscaling, and submits a job immediately. A valid trial needs a completed job with a first token and an instance start within 2 s of enqueue. The driver also rejects starts before the return to autoscaling, using the same clock tolerance. The measured window starts on an already deployed revision, after image import and warmup.
- Cloud Run logs record instance startup, container output and vLLM readiness. Redis records enqueue and first token. vLLM logs supply its own boot timings.
- The Hugging Face variants fetch weights during startup. In one attempt Hugging Face returned HTTP 429 to Cloud Run's shared egress IP and vLLM exited.
- E1 used a worker that pooled idle backend connections. The worker opened a fresh connection for each request before E2c.

### Cloud Run cold starts

Enqueue to first token for Qwen2.5-1.5B-Instruct in fp16. The median and range use valid trials.

| Setup | Median (ms) | Range (ms) | Valid / attempted | Region |
|---|---:|---:|---:|---|
| [E1 · Hugging Face, default](../results/cloudrun-gpu/e1/20261202T221242Z-76c10ec5/summary.json) | 175764 | 157815 to 192122 | 5 of 7 | europe-west1 |
| [E2a · GCS volume, default](../results/cloudrun-gpu/e2a/20261203T182425Z-4bb47f59/summary.json) | 165066 | 159001 to 173585 | 5 of 7 | europe-west1 |
| [E2a · GCS volume, eager](../results/cloudrun-gpu/e2a/20261203T190301Z-699f8b80/summary.json) | 125579 | 123564 to 127333 | 5 of 7 | europe-west1 |
| [E2b · Baked image, default](../results/cloudrun-gpu/e2b/20261203T183043Z-4bbb33e5/summary.json) | 106946 | 102855 to 143138 | 5 of 7 | europe-west1 |
| [E2b · Baked image, eager](../results/cloudrun-gpu/e2b-eager/20261203T184913Z-9b27ef64/summary.json) | 68979 | 67135 to 69010 | 5 of 6 | europe-west1 |
| [E2c · Hugging Face, eager](../results/cloudrun-gpu/e2c/20261203T013117Z-977fc07c/summary.json) | 149935 | 131817 to 189861 | 5 of 5 | europe-west1 |
| [Best measured setup (E2b · Baked image, eager)](../results/cloudrun-gpu/e2b-eager/20261203T184913Z-9b27ef64/summary.json) | 68979 | 67135 to 69010 | 5 of 6 | europe-west1 |

E1 and E2c overlap from 157815 to 189861 ms. The sample counts and overlapping ranges limit what the medians establish.

The first E2a rollout stalled while loading the checkpoint from the default Cloud Storage FUSE mount. The measured E2a variants use a fresh 4 GiB in-memory FUSE file cache per instance with cache fills enabled for range reads. [Excluded rollout](../results/cloudrun-gpu/e2a/20261203T181604Z-3356c95f/REJECTED.txt) · [Volume cache settings](https://docs.cloud.google.com/run/docs/configuring/services/cloud-storage-volume-mounts#configure_caching_settings)

E2a staged 3098955668 bytes in the regional GCS bucket. Download and upload took 83.156 s, including 61.071 s in the upload step. [Weight copy evidence](../results/cloudrun-gpu/setup/e2a-20261203T181552Z-85340256/artifact.json)

E2b used a 16319122078-byte image with digest `sha256:adbd547cb17d4204121a8c96e9ce3c5e82a659a7a7ed37e346855070436941aa`. The eager arm reused the E5b service after its burst measurement. [Artifact Registry evidence](../results/cloudrun-gpu/setup/e2b-20261203T183035Z-9e8e02cb/registry-size.json)

The baked eager range is below the other observed ranges. The default GCS range overlaps with both Hugging Face ranges, and the default baked range overlaps with GCS eager and Hugging Face eager. [Pairwise range intersections](../results/cloudrun-gpu/cold-comparison/20261203T194201Z-da9784af/summary.json)

### Cloud Run revision replacement

| E3 run | Accepted | Done | Unresolved | Lost | Failed / dead | Redelivered | Replacements | Duplicate completions |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| [Original](../results/cloudrun-gpu/e3/20261203T032737Z-d5307591/jobs.csv) | 200 | 196 | 4 | 0 | 0 / 0 | 12 | 2 | Unavailable |
| [Rerun](../results/cloudrun-gpu/e3/20261203T060500Z-febab646/summary.json) | 200 | 200 | 0 | 0 | 0 / 0 | 42 | 2 | [0](../results/cloudrun-gpu/e3/20261203T060500Z-febab646/duplicates.json) |

Four jobs in the original run were still running at collection stop. The saved summary omitted running jobs from its unresolved count. The cause of those stalls is unproven. In `8830d85` the worker added a shared deadline across scale-up retries and a separate idle timeout for streaming responses. A stalled stream returns a retryable error and leaves the job pending for the Redis reclaimer. The rerun duplicate count came from all job hashes. The worker did not export a duplicate counter series.

### Cloud Run bursts

Burst latency is measured from job creation to completion.

| Run | Idle gap (s) | Burst 1 done | Burst 1 p50 / p95 (ms) | Burst 2 done | Burst 2 p50 / p95 (ms) | Burst 2 |
|---|---:|---:|---:|---:|---:|---|
| [E5](../results/cloudrun-gpu/e5/20261203T030630Z-d8274296/summary.json) | 600 | 50 of 50 | 155269 / 159304 | 50 of 50 | 5222 / 9837 | Warm |
| [E5b rerun](../results/cloudrun-gpu/e5b/20261203T181328Z-ad410d8c/summary.json) | 1200 | 50 of 50 | 143655 / 147892 | 50 of 50 | 135251 / 140576 | Cold |

E5 submitted the second burst after a 600 s gap. Cloud Run can retain idle GPU instances for up to 10 minutes, and the logs show that the second burst used the original instance. [Cloud Run autoscaling](https://docs.cloud.google.com/run/docs/about-instance-autoscaling#idle-instances-and-minimizing-cold-starts)

The first E5b attempt was excluded. The bursts finished 27 of 50 and 45 of 50 jobs, and the worker logged 47 missing-token-file errors. [First-attempt summary](../results/cloudrun-gpu/e5b/20261203T060504Z-c263bdcf/summary.json) · [Worker log](../results/cloudrun-gpu/e5b/20261203T060504Z-c263bdcf/worker.log)

The rerun used E2c eager with the same seed of 42 and 50 jobs per burst as E5. The worker build included retries for transient token-file reads. Cloud Run logged a new instance start at the second burst after the longer idle. [Rerun settings](../results/cloudrun-gpu/e5b/20261203T181328Z-ad410d8c/settings.json) · [Revision logs](../results/cloudrun-gpu/e5b/20261203T181328Z-ad410d8c/logs.json)

### Cloud Run cold start by model size (E6)

Hugging Face weights with `--enforce-eager`. Enqueue to first token and vLLM boot timings over valid trials.

| Model | Median (ms) | Range (ms) | Download median (s) | Model load median (s) | Valid / attempted | Region |
|---|---:|---:|---:|---:|---:|---|
| [Qwen2.5-0.5B-Instruct](../results/cloudrun-gpu/e6/20261203T015903Z-0ac62a2d/summary.json) | 83755 | 82082 to 110192 | 14.73 | 15.77 | 3 of 3 | europe-west1 |
| [Qwen2.5-1.5B-Instruct](../results/cloudrun-gpu/e6/20261203T021431Z-c3211677/summary.json) | 128111 | 120346 to 146073 | 56.36 | 59.03 | 3 of 6 | europe-west1 |
| [Qwen2.5-7B-Instruct-AWQ](../results/cloudrun-gpu/e6/20261203T024431Z-3ddd3435/summary.json) | 200071 | 171724 to 216010 | 114.30 | 116.89 | 3 of 3 | europe-west1 |

Download and model load medians are truncated to two decimals. Three valid trials per size support only a rough ordering. Download time grows with checkpoint size and accounts for most of the change in median.

### Cloud Run throughput by concurrency (E7)

Qwen2.5-1.5B-Instruct with `--enforce-eager`, 128 max tokens, one warm L4 instance. Latency runs from job creation to completion. [throughput.csv](../results/cloudrun-gpu/e7/20261203T035303Z-9a9d3b06/throughput.csv)

| Concurrency | Jobs | Done | p50 (ms) | p95 (ms) | Generated tokens | Wall (s) | Tokens/s |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 32 | 32 | 21089 | 37337 | 1927 | 38.918 | 49.5 |
| 4 | 32 | 32 | 6570 | 11358 | 1937 | 11.422 | 169.6 |
| 16 | 64 | 64 | 3138 | 5223 | 3347 | 5.827 | 574.4 |
| 32 | 128 | 128 | 3015 | 5289 | 6287 | 6.73 | 934.2 |

The non-eager E7 run is excluded; see [Cloud Run exclusions](#cloud-run-exclusions).

### Cloud Run cost

List-price estimates use the Cloud Monitoring billable instance time metric. Each always-on comparison uses the same elapsed window as its scale-to-zero measurement. The full session includes development runs. [Cloud Run list price, fetched 2026-12-02](https://cloud.google.com/run/pricing)

| E4 window | Wall seconds | Billable instance seconds | GPU hours | Scale to zero (USD) | Always on (USD) |
|---|---:|---:|---:|---:|---:|
| [Original development session](../results/cloudrun-gpu/e4/20261203T044702Z-22ee8895/billing.json) | 31622.304 | 21267.452 | 5.908 | 8.39 | 12.48 |
| [E5](../results/cloudrun-gpu/e4/20261203T060523Z-99dd8252/billing.json) | 770.321 | 680.628 | 0.189 | 0.27 | 0.30 |
| [E5b](../results/cloudrun-gpu/e4/20261203T184604Z-e796496d/billing.json) | 1489.833 | 822.915 | 0.229 | 0.32 | 0.59 |

All costs in this table are computed estimates. For E5b the estimate prorates the monitoring samples that cross the burst window boundaries.

Across all Cloud Run GPU sessions, Monitoring reported 36235.249 billable instance seconds (10.065 GPU hours), for $14.30 in estimated Cloud Run charges. The final listings show zero prefixed services, buckets and repositories. [All-session calculation](../results/cloudrun-gpu/accounting/20261203T194533Z-2872acb3/billing.json) · [Teardown proof](../results/cloudrun-gpu/teardown/20261203T194207Z-373b5d40/proof.txt)

### Cloud Run exclusions

Within the reported E1 series, trial 2 had an instance start 2377 ms before enqueue. Trial 5 recorded output from the previous instance shutting down, with no fresh instance-start marker or first token before collection stopped. [E1 trial timings](../results/cloudrun-gpu/e1/20261202T221242Z-76c10ec5/trials.csv) · [Trial 5 logs](../results/cloudrun-gpu/e1/20261202T221242Z-76c10ec5/trial-5-logs.json)

Earlier failed attempts are recorded under `results/cloudrun-gpu/*-rejected/` with a `REJECTED.txt` in each run.

1. E1 `20261202T202826Z-5bbf64c1`, `20261202T203925Z-bfcc1649`: rollout pre-started the revision, so the job hit a warm backend.
2. E1 `20261202T205131Z-059f7c6f`: Cloud Run 429 during boot was treated as a client error. The worker now retries 429 in place.
3. E1 `20261202T210034Z-8043f6f0`, `20261202T211053Z-a0609bc8`: the worker's startup health poll or a leftover job started the instance before enqueue.
4. E1 `20261202T213330Z-4874d037`, `20261202T214250Z-69929901`: the first attempt started an instance before enqueue after the scaling switch. The second stopped after an HTTP 500.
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
