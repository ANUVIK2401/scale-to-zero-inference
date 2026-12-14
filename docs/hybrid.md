# Hybrid inference on Cloud Run

The Rust gateway uses two independent Redis Streams when `CHAT_REDIS_URL` is set. Run one worker per database, each pointing at its own vLLM backend. The chat service keeps one L4 warm. The batch service has a minimum of zero and starts when its worker calls the backend. The workers and Redis remain running locally. This test isolates GPU capacity and does not measure a fully serverless stack.

| HTTP request | Queue | Cloud Run instances |
|---|---|---|
| POST /v1/chat/completions | CHAT_REDIS_URL | 1 |
| POST /v1/jobs | REDIS_URL | 0–1 |

Each queue owns its own admission limit, idempotency keys, results and reclaim loop. A chat request that exceeds the synchronous timeout returns HTTP 202 with a Location under `/v1/chat/jobs/{id}`. Follow the returned URL. Batch polling stays at `/v1/jobs/{id}`. With no chat database configured, the original single-queue behavior remains available. The gateway checks that the databases are distinct at startup. The additional metrics are `chat_queue_lag` and `chat_queue_pending`.

The optional `docker-compose.hybrid.yml` overlay adds a chat worker to the existing Cloud Run stack. Use separate private endpoints in `CHAT_BACKEND_URL` and `BACKEND_URL` and a refreshed identity token in `TOKEN_DIR/token`. A newly launched worker checks backend health once, so starting the batch worker also warms the backend. There are no periodic backend probes. The timed driver below launches that worker at first enqueue. For long-running deployments keep both workers running and allow Cloud Run to idle between bursts.

## V13 · Bake the weights into the image

The [three L4 deployments](../results/cloudrun-gpu/hybrid/s2z-pair-85af533c80/services.json) ran the same image digest. Both V12 and V13 used eager mode, 32 in-flight batch requests, a dedicated chat GPU and shutdown after the queue drained. V13 loaded Qwen2.5-1.5B-Instruct from the container filesystem, removing the runtime model download. Each policy handled 100 chats and two bursts of 50 jobs, 18 minutes apart. The warm control shared chat and ran 100 additional batch requests.

| Client measurement | V12 download | V13 baked |
|---|---:|---:|
| On-demand job p50 | 137.0 s | 74.4 s |
| On-demand job p95 | 162.3 s | 93.7 s |
| First / second burst p50 | 161.7 / 136.6 s | 93.2 / 73.8 s |
| Warm batch p50 | 1.26 s | 1.27 s |
| Chat p50 / p95 | 412.8 / 616.4 ms | 413.6 / 617.1 ms |
| Billable time saved vs two warm GPUs | 41.4% | 44.1% |

[Request records](../results/cloudrun-gpu/hybrid/s2z-pair-85af533c80/trace.json) use nearest rank. The pooled p50 is the 50th fastest of 100 jobs. Within each burst, jobs share a cold start. Two starts per run limit generalization. The 46% drop measures individual job latency across runs. It does not measure the time for the entire queue to drain.

[Monitoring and shutdown evidence](../results/cloudrun-gpu/hybrid/s2z-pair-85af533c80/summary.json) covers 14 matched minutes and 10 verified off minutes. Hybrid used 26.8 of 48.0 GPU-minutes relative to the warm configuration. This excludes image build and storage, local services, provisioning outside the window, credits and invoice adjustments.

Recompute offline from the repository root.

```sh
tools/.venv/bin/python tools/hybrid_results.py results/cloudrun-gpu/hybrid/s2z-pair-85af533c80
```

To repeat the live run, first provision a regional repository and build the image using `deploy/cloudrun/Dockerfile.baked` with the tag `s2z-vllm-qwen2.5-1.5b:v0.10.2`. Set `S2Z_BAKED_REPO` to that repository name in the launcher's environment and follow the packed workflow below. The trial repository was deleted after measurement. Unset the variable to reproduce V12.

## V12 · Faster shutdown and more concurrent batch requests

[Validated results](../results/cloudrun-gpu/hybrid/s2z-pair-8257af54c7/summary.json) · [300 responses](../results/cloudrun-gpu/hybrid/s2z-pair-8257af54c7/trace.json) · [Scaling commands](../results/cloudrun-gpu/hybrid/s2z-pair-8257af54c7/cooldown.json) · [Instance events](../results/cloudrun-gpu/hybrid/s2z-pair-8257af54c7/lifecycle.json) · [Raw meter](../results/cloudrun-gpu/hybrid/s2z-pair-8257af54c7/monitoring.json)

The December 14 test ran from 00:52 to 01:16 Pacific. Both batch workers offered up to 32 simultaneous requests to vLLM for continuous batching. Chat stayed at four. Once all queued jobs succeeded and the consumer group had zero pending entries and zero lag for ten seconds, the controller stopped the batch worker, checked again and requested manual scaling to zero. Upon new arrivals it restored autoscaling before starting the worker. This is a benchmark controller for a dedicated, untrimmed stream. It scans completed jobs, needs Cloud Run update permissions and runs only with the driver. The controller and local Redis must stay available. It does not change a platform cooldown setting.

| Observed result | V11 | V12 |
|---|---:|---:|
| First drain to model shutdown | 615 s | 19 s |
| Warm batch median | 4.26 s | 1.26 s |
| On-demand median | 134 s | 137 s |
| On-demand p95 | 237 s | 162 s |
| Chat median | 413 ms | 413 ms |
| Chat p95 | 614 ms | 616 ms |
| Combined billable GPU-minutes | 43.6 | 28.1 |
| Reduction vs each run’s own warm control | 9.3% | 41.4% |

Each run used the same schedule. Warm batch median fell 70.5% across runs. Cold load variability and concurrency both affect the timings. A single trial does not establish a general latency guarantee. The 100 chats are shared by the two policies in each run. Comparing V12 with V11 directly gives 35.4% less combined billable time.

For V12 the warm control consumed 48.0 GPU-minutes including chat. The elastic batch service reported 247.4 seconds against 1,440.0 warm batch seconds, saving 82.8% on batch alone. Cloud Monitoring reported all 24 warm minutes and 15 elastic minutes. Nine missing elastic minutes were entirely inside the interval between confirmed manual zero and the request to restore autoscaling, with shutdown and restart corroborated by application logs. Only those gaps count as zero. Restricting the analysis to [15 directly matched minutes](../results/cloudrun-gpu/hybrid/s2z-pair-8257af54c7/matched.json) yields 36.3% less combined billable time. Monitoring time can differ from wall-clock instance lifetime. These are usage figures before any pricing or credits.

Recompute V12 offline from the repository root.

```sh
tools/.venv/bin/python tools/hybrid_results.py results/cloudrun-gpu/hybrid/s2z-pair-8257af54c7
```

## V11 results

[Final run](../results/cloudrun-gpu/hybrid/s2z-pair-1a6eb97cda/summary.json) on December 13, 2026, 11:14–11:38 PM Pacific. All 300 client results arrived within the window. The elastic worker retried 11 HTTP 429 and six HTTP 500 responses. No status poll needed a retry.

| Metric | Both warm | Hybrid |
|---|---:|---:|
| Chat replies, shared | 100/100 | 100/100 |
| Median / p95 chat | 413 / 614 ms | 413 / 614 ms |
| Batch jobs | 100/100 | 100/100 |
| Median batch completion, first 50 | 5.1 s | 235.0 s |
| Median batch completion, second 50 | 3.3 s | 131.2 s |
| Batch billable instance seconds | 1,440.16 | 1,173.00 |
| Shared chat billable instance seconds | 1,440.07 | 1,440.07 |
| Combined GPU-minutes | 48.00 | 43.55 |

Across all 24 matched minutes Cloud Monitoring reported 267.16 fewer billable instance seconds. That is an 18.6% reduction for the batch service and 9.3% overall, computed before rounding. All services use the same resource configuration. A percentage reduction in metered time translates to the same percentage in gross time-based compute cost at identical constant rates. No invoice or credit adjustment was used. The actual experiment ran three services concurrently, so its total usage includes both batch services.

The batch model shut down at 11:28:13 PM and restarted at 11:32 PM. Cold starts took minutes. Keep latency-sensitive work warm and use the batch queue for workloads with sufficient deadline slack. This was a single, low-rate test with short prompts. Measure realistic concurrency and tail latency before extrapolating to a larger fleet.

[Trace](../results/cloudrun-gpu/hybrid/s2z-pair-1a6eb97cda/trace.json) · [Cloud Monitoring](../results/cloudrun-gpu/hybrid/s2z-pair-1a6eb97cda/monitoring.json) · [Service events](../results/cloudrun-gpu/hybrid/s2z-pair-1a6eb97cda/lifecycle.json) · [Worker counters](../results/cloudrun-gpu/hybrid/s2z-pair-1a6eb97cda/retry-metrics.txt)

## Paired experiment

One physical chat stream is shared by both comparisons. Two batch workers receive identical prompts on separate databases at the same times. Across three GPUs that makes 300 distinct requests, with 200 requests per policy. This design tests batch policy while holding chat traffic fixed. It cannot establish how much isolating chat improves latency over a shared queue.

- Qwen2.5-1.5B-Instruct, vLLM 0.10.2 eager mode, 16 output tokens maximum, temperature zero, concurrency four per worker. All three services use the same image digest, 8 vCPU, 32 GiB RAM, one NVIDIA L4 each in europe-west1.
- 100 chats at 14.3-second intervals. Each batch lane receives 50 requests at minute zero and 50 at minute 18. A 24-minute window includes the initial cold start and the idle interval. Activity outside the window, including setup and teardown, is excluded.
- Latency runs from the client sending a POST to receiving a completed result, including network and polling. Percentiles use nearest rank. A deferred chat, missing output, duplicate ID, missed schedule or unsuccessful completion invalidates the comparison.
- Each total adds the same chat time to one batch service. Compare only complete UTC minutes for which all three revisions reported Cloud Monitoring billable instance time. Zero readings count. Missing minutes are excluded on every lane. Never treat an unreported minute as free. A GPU-minute here means one minute of reported instance time with one L4 attached. This does not measure utilization, energy, net charges or full deployment costs.

## Reproduction

Run from the repository root with the tools virtual environment, Rust binaries, Redis and an authenticated Google Cloud CLI. The offline check recomputes the results from saved data without starting cloud resources.

```sh
tools/.venv/bin/python tools/hybrid_results.py results/cloudrun-gpu/hybrid/s2z-pair-1a6eb97cda
```

The following **metered** command creates three private GPU services in the project named in `tools/cloudrun_bench.py`. Verify the project and available credits first. Run on an awake machine with free loopback ports 16583, 18380–18381 and 19380–19382. Keep the launcher alive through deletion. It checks for a release file and expires after 55 minutes while running. A machine crash can interrupt cleanup.

```sh
cargo build -p gateway -p worker
tools/.venv/bin/python -u tools/hybrid_run.py --lease-three-l4
```

In another terminal at the repository root, after all three image digests print, enter the directory printed by the launcher when prompted.

```sh
read -r RUN
tools/.venv/bin/python tools/hybrid_pair.py "$RUN" --packed &&
  sleep 155 &&
  tools/.venv/bin/python tools/hybrid_meter.py "$RUN" &&
  gcloud logging read "resource.type=\"cloud_run_revision\" AND resource.labels.service_name=\"${RUN##*/}-elastic\" AND (textPayload:\"Starting new instance\" OR textPayload:\"Application startup complete\" OR textPayload:\"Application shutdown complete\")" --project=project-906be6f7-8479-464b-a26 --limit=50 --format='json(timestamp,resource.labels.service_name,textPayload)' > "$RUN/lifecycle.json" &&
  tools/.venv/bin/python tools/hybrid_results.py "$RUN"
```

Check that the three generated names in `names.json` are gone. If cleanup was interrupted, verify the names against the project before deleting any remaining trial services.

```sh
gcloud run services list --region=europe-west1 --project=project-906be6f7-8479-464b-a26
```

## Trial history

- `s2z-pair-2de7dab852` stopped during local gateway startup before traffic. The harness now polls readiness.
- [First full trace](../results/cloudrun-gpu/hybrid/s2z-pair-1defff414a/trace.json) finished 100 chats and 100 warm controls. Only 94 elastic jobs completed by the deadline. Six HTTP 500 responses during scale-up left jobs pending until the original visibility timeout. The validation step rejected this run. Its usage figures are excluded from the demo.
- Cloud Run workers now retry HTTP 500, 502, 503 and 504 responses before the stream begins. Each retry refreshes authentication and uses the same original request deadline. Retries can repeat computation if the backend already processed the request. The Redis claim and completion logic still protect the stored result.
- [Second full trace](../results/cloudrun-gpu/hybrid/s2z-pair-abb92c9011/trace.json) has 100 chat replies and 100 warm controls. The [elastic worker](../results/cloudrun-gpu/hybrid/s2z-pair-abb92c9011/retry-metrics.txt) completed 100 after 38 retries. A Redis timeout produced HTTP 503 for 50 client polls. This run also failed validation. The gateway now uses a five-second Redis response timeout, and the client retries a 503 on a status read up to three times with backoff, recording the delay and retry count. It never resubmits the job.
