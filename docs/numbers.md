# GKE experiment numbers

## Smoke

| Measure | Value | Source |
|---|---|---|
| Node provisioning (ms) | 62000 | [outcome.json](../results/gke/smoke/20261129T194847Z-8b70283c/outcome.json) |
| Image pull (ms) | 91424 | [outcome.json](../results/gke/smoke/20261129T194847Z-8b70283c/outcome.json) |
| Model load (ms) | 18495 | [outcome.json](../results/gke/smoke/20261129T194847Z-8b70283c/outcome.json) |
| Enqueue to first token (ms) | 184366 | [outcome.json](../results/gke/smoke/20261129T194847Z-8b70283c/outcome.json) |
| Job finish to worker node removal (s) | 440 | [scale-down-summary.json](../results/gke/smoke/20261129T194847Z-8b70283c/scale-down-summary.json) |
| Worker pod removal to worker node removal (s) | 126 | [scale-down-summary.json](../results/gke/smoke/20261129T194847Z-8b70283c/scale-down-summary.json) |

The GKE smoke job finished and the system node stayed Ready after the worker node disappeared. [outcome.json](../results/gke/smoke/20261129T194847Z-8b70283c/outcome.json) · [scale-down-summary.json](../results/gke/smoke/20261129T194847Z-8b70283c/scale-down-summary.json)

The earlier smoke attempt returned a completed job through the local kind gateway. The GKE profiler captured no worker node or phase timings and marked the attempt failed. [Outcome](../results/gke/smoke/20261129T194741Z-7187afc3/outcome.json) · [phases.csv](../results/gke/smoke/20261129T194741Z-7187afc3/phases.csv) · [node.json](../results/gke/smoke/20261129T194741Z-7187afc3/node.json) · [Port-forward incident](../PROGRESS.md#open-issues)

## E1 and E2a cold starts

E1 used stock Ollama and fetched the model at startup. E2a embedded the model in the image.

| Variant | Recorded attempts | Passed | Failed | Failure reasons | Attempt sources |
|---|---|---|---|---|---|
| E1 | 5 | 5 | 0 | None | [20261129T201907Z-7a371bea](../results/gke/e1/20261129T201907Z-7a371bea/outcome.json)<br>[20261129T202343Z-990d29d0](../results/gke/e1/20261129T202343Z-990d29d0/outcome.json)<br>[20261129T202808Z-13148c9a](../results/gke/e1/20261129T202808Z-13148c9a/outcome.json)<br>[20261129T203251Z-a6a99044](../results/gke/e1/20261129T203251Z-a6a99044/outcome.json)<br>[20261129T203718Z-f58c0564](../results/gke/e1/20261129T203718Z-f58c0564/outcome.json) |
| E2a | 5 | 5 | 0 | None | [20261129T204200Z-ac05e175](../results/gke/e2/baked/20261129T204200Z-ac05e175/outcome.json)<br>[20261129T204634Z-d9131a05](../results/gke/e2/baked/20261129T204634Z-d9131a05/outcome.json)<br>[20261129T205109Z-1ff33daf](../results/gke/e2/baked/20261129T205109Z-1ff33daf/outcome.json)<br>[20261129T205542Z-9105ca99](../results/gke/e2/baked/20261129T205542Z-9105ca99/outcome.json)<br>[20261129T210019Z-b067301c](../results/gke/e2/baked/20261129T210019Z-b067301c/outcome.json) |

Median and maximum timings use the passed outcomes above. [E1/E2a comparison source](../results/gke/e2/summary.md)

| Phase | E1 median (ms) | E1 max (ms) | E2a median (ms) | E2a max (ms) | Median change (ms) | Median change (%) |
|---|---|---|---|---|---|---|
| Node provisioning | 64000 | 67000 | 64000 | 81000 | 0 | +0.0% |
| Image pull | 94352 | 99164 | 100631 | 114433 | 6279 | +6.7% |
| Model load | 15917 | 19867 | 7415 | 8822 | -8502 | -53.4% |
| Enqueue to first token | 194981 | 197584 | 186156 | 211441 | -8825 | -4.5% |

| Variant | Run | Node provisioning (ms) | Image pull (ms) | Model load (ms) | Enqueue to first token (ms) | Reset to zero nodes (s) | Sources |
|---|---|---|---|---|---|---|---|
| E1 | 20261129T201907Z-7a371bea | 64000 | 95288 | 19278 | 194981 | 66 | [Timings](../results/gke/e1/20261129T201907Z-7a371bea/outcome.json) · [Reset](../results/gke/e1/20261129T201907Z-7a371bea/settings.json) |
| E1 | 20261129T202343Z-990d29d0 | 65000 | 93383 | 15917 | 185675 | 65 | [Timings](../results/gke/e1/20261129T202343Z-990d29d0/outcome.json) · [Reset](../results/gke/e1/20261129T202343Z-990d29d0/settings.json) |
| E1 | 20261129T202808Z-13148c9a | 61000 | 99164 | 19867 | 197584 | 71 | [Timings](../results/gke/e1/20261129T202808Z-13148c9a/outcome.json) · [Reset](../results/gke/e1/20261129T202808Z-13148c9a/settings.json) |
| E1 | 20261129T203251Z-a6a99044 | 62000 | 89896 | 15364 | 183216 | 70 | [Timings](../results/gke/e1/20261129T203251Z-a6a99044/outcome.json) · [Reset](../results/gke/e1/20261129T203251Z-a6a99044/settings.json) |
| E1 | 20261129T203718Z-f58c0564 | 67000 | 94352 | 13446 | 195694 | 72 | [Timings](../results/gke/e1/20261129T203718Z-f58c0564/outcome.json) · [Reset](../results/gke/e1/20261129T203718Z-f58c0564/settings.json) |
| E2a | 20261129T204200Z-ac05e175 | 63000 | 101917 | 7415 | 183527 | 76 | [Timings](../results/gke/e2/baked/20261129T204200Z-ac05e175/outcome.json) · [Reset](../results/gke/e2/baked/20261129T204200Z-ac05e175/settings.json) |
| E2a | 20261129T204634Z-d9131a05 | 64000 | 100631 | 8822 | 186156 | 75 | [Timings](../results/gke/e2/baked/20261129T204634Z-d9131a05/outcome.json) · [Reset](../results/gke/e2/baked/20261129T204634Z-d9131a05/settings.json) |
| E2a | 20261129T205109Z-1ff33daf | 63000 | 97237 | 4883 | 185986 | 72 | [Timings](../results/gke/e2/baked/20261129T205109Z-1ff33daf/outcome.json) · [Reset](../results/gke/e2/baked/20261129T205109Z-1ff33daf/settings.json) |
| E2a | 20261129T205542Z-9105ca99 | 67000 | 95891 | 7570 | 192158 | 71 | [Timings](../results/gke/e2/baked/20261129T205542Z-9105ca99/outcome.json) · [Reset](../results/gke/e2/baked/20261129T205542Z-9105ca99/settings.json) |
| E2a | 20261129T210019Z-b067301c | 81000 | 114433 | 5600 | 211441 | 77 | [Timings](../results/gke/e2/baked/20261129T210019Z-b067301c/outcome.json) · [Reset](../results/gke/e2/baked/20261129T210019Z-b067301c/settings.json) |

| Image | Compressed layer bytes | Source |
|---|---|---|
| gateway | 30767287 | [images.json](../results/gke/images/93de1c8d6449-20261129193412/images.json) |
| worker | 31410999 | [images.json](../results/gke/images/93de1c8d6449-20261129193412/images.json) |
| ollama | 3392767881 | [images.json](../results/gke/images/93de1c8d6449-20261129193412/images.json) |
| ollama-baked | 3777858386 | [images.json](../results/gke/images/93de1c8d6449-20261129193412/images.json) |

## E2b Image streaming

Each cell shows median / maximum in milliseconds. E2b statistics use complete profiles with streaming confirmed for Ollama. [Per-attempt timings and evidence](../results/gke/e2/summary.md)

| Phase | E1 | E2a | E2b-stock | E2b-baked |
|---|---:|---:|---:|---:|
| Enqueue to first token | 194981 / 197584 | 186156 / 211441 | 115705 / 117277 | 111325 / 150544 |
| Enqueue to KEDA activation | 2970 / 3649 | 2822 / 3631 | 898 / 2554 | 3924 / 4291 |
| Pod creation timestamp minus activation | 0 / 0 | 0 / 0 | -1213 / 0 | 0 / 0 |
| Pod creation to autoscaler request | 2000 / 4000 | 2000 / 4000 | 2000 / 2000 | 2000 / 3000 |
| Autoscaler request to node Ready | 63000 / 63000 | 62000 / 79000 | 66000 / 74000 | 66000 / 76000 |
| Node provisioning | 64000 / 67000 | 64000 / 81000 | 68000 / 76000 | 68000 / 77000 |
| Image pull (sum of pod pull durations) | 94352 / 99164 | 100631 / 114433 | 4829 / 8047 | 7701 / 50252 |
| Node Ready to Ollama start | 106000 / 111000 | 112000 / 119000 | 11000 / 11000 | 12000 / 58000 |
| Pod scheduled to Ollama start | 105000 / 111000 | 110000 / 119000 | 9000 / 11000 | 11000 / 56000 |
| Ollama pull end to Ollama start | 0 / 1000 | 0 / 2000 | 0 / 1000 | 1000 / 1000 |
| Model load (Ollama start to backend ready) | 15917 / 19867 | 7415 / 8822 | 29704 / 34383 | 13379 / 19124 |
| Backend ready to first token | 2703 / 2733 | 2512 / 2869 | 4881 / 5415 | 9818 / 13022 |
| First token to job finish | 693 / 699 | 696 / 748 | 1023 / 1212 | 1060 / 1200 |

E2b-stock changed median enqueue-to-first-token by -79276 ms (-40.7%) versus E1. The maximum changed by -80307 ms.
E2b-baked changed median enqueue-to-first-token by -74831 ms (-40.2%) versus E2a. The maximum changed by -60897 ms.
E2b-stock median reported pull was 4829 ms versus 94352 ms for E1. Median Ollama start to backend readiness was 29704 ms versus 15917 ms.
E2b-baked median reported pull was 7701 ms versus 100631 ms for E2a. Median Ollama start to backend readiness was 13379 ms versus 7415 ms.

| Variant | Attempts | Passed | Failed or excluded |
|---|---:|---:|---:|
| E1 | 5 | 5 | 0 |
| E2a | 5 | 5 | 0 |
| E2b-stock | 6 | 5 | 1 |
| E2b-baked | 5 | 5 | 0 |

Reported image pull sums Kubernetes Pulled durations for the worker pod. Image streaming can defer reads into container startup and inference. The scheduling-to-start interval includes the Ollama image pull and work before the container starts. Enqueue-to-first-token captures these effects together. The pod creation and activation timestamps can differ in precision. A negative difference reflects the recorded timestamps.

The stock image was restored, with zero desired replicas, ready replicas, worker pods, and worker nodes. [Final capacity](../results/gke/e2/streaming-baked/20261130T000044Z-8072e39a/final-capacity.json)

## E3 worker failures

The gateway and Redis loopback forwards were healthy and the worker replicas and node count started at zero. [preflight.txt](../results/gke/e3/kill/20261129T213512Z-e316b3d2/preflight.txt)

Each scenario submitted a 200-job burst with seed 42 and a 32-token cap. Duplicate completions are summed from the per-job Redis counters after drain. [settings.json](../results/gke/e3/kill/20261129T213512Z-e316b3d2/settings.json)

| Scenario | Jobs | Lost | Done | Failed | Dead | Duplicates | Unresolved | Sources |
|---|---|---|---|---|---|---|---|---|
| kill | 200 | 0 | 200 | 0 | 0 | 0 | 0 | [outcome.json](../results/gke/e3/kill/20261129T213512Z-e316b3d2/outcome.json) · [actions.json](../results/gke/e3/kill/20261129T213512Z-e316b3d2/actions.json) · [settings.json](../results/gke/e3/kill/20261129T213512Z-e316b3d2/settings.json) |
| scaledown | 200 | 0 | 200 | 0 | 0 | 0 | 0 | [outcome.json](../results/gke/e3/scaledown/20261129T215402Z-bde4c773/outcome.json) · [actions.json](../results/gke/e3/scaledown/20261129T215402Z-bde4c773/actions.json) · [settings.json](../results/gke/e3/scaledown/20261129T215402Z-bde4c773/settings.json) |
| node-delete | 200 | 0 | 200 | 0 | 0 | 0 | 0 | [outcome.json](../results/gke/e3/node-delete/20261129T220907Z-3c7a9f4d/outcome.json) · [actions.json](../results/gke/e3/node-delete/20261129T220907Z-3c7a9f4d/actions.json) · [settings.json](../results/gke/e3/node-delete/20261129T220907Z-3c7a9f4d/settings.json) |

The kill scenario force-deleted 25 ready worker pods. The scaledown scenario recorded KEDA setting desired replicas to zero and restoring scaling. The node-delete scenario issued 1 confirmed worker VM deletion. [Kill actions](../results/gke/e3/kill/20261129T213512Z-e316b3d2/actions.json) · [Scaledown actions](../results/gke/e3/scaledown/20261129T215402Z-bde4c773/actions.json) · [Node-delete actions](../results/gke/e3/node-delete/20261129T220907Z-3c7a9f4d/actions.json)

## E5 burst-idle-burst

The primer finished 1 job. The measured run used seed 42 and paused for 600 seconds between bursts. [Primer outcome](../results/gke/e5/20261129T222421Z-021af08b/primer/outcome.json) · [settings.json](../results/gke/e5/20261129T222421Z-021af08b/settings.json)

| Phase | Jobs | Done | TTFT samples | TTFT p50 (ms) | TTFT p95 (ms) | Latency samples | Latency p50 (ms) | Latency p95 (ms) | Sources |
|---|---|---|---|---|---|---|---|---|---|
| Warm | 50 | 50 | 50 | 41806 | 78051.45 | 50 | 43109 | 79345.05 | [summary.json](../results/gke/e5/20261129T222421Z-021af08b/summary.json) · [outcome.json](../results/gke/e5/20261129T222421Z-021af08b/outcome.json) · [jobs.csv](../results/gke/e5/20261129T222421Z-021af08b/jobs.csv) |
| Cold | 50 | 50 | 50 | 242158 | 271144.1 | 50 | 243630 | 272654.25 | [summary.json](../results/gke/e5/20261129T222421Z-021af08b/summary.json) · [outcome.json](../results/gke/e5/20261129T222421Z-021af08b/outcome.json) · [jobs.csv](../results/gke/e5/20261129T222421Z-021af08b/jobs.csv) |

| Before submit | Desired replicas | Ready replicas | Worker pods | Worker nodes | Source |
|---|---|---|---|---|---|
| Warm | 1 | 1 | 1 | 1 | [checkpoints.json](../results/gke/e5/20261129T222421Z-021af08b/checkpoints.json) |
| Cold | 0 | 0 | 0 | 0 | [checkpoints.json](../results/gke/e5/20261129T222421Z-021af08b/checkpoints.json) |

The observation window began after the primer and covered both bursts and the idle interval. Its 172 capacity samples produced 642.787 ready replica-seconds and 1266.118 node-seconds. [summary.json](../results/gke/e5/20261129T222421Z-021af08b/summary.json) · [metrics.csv](../results/gke/e5/20261129T222421Z-021af08b/metrics.csv)

After the reset, the worker pool had 0 Kubernetes nodes and 0 worker VMs. The deployment had 0 desired replicas, 0 ready replicas, and 0 worker pods. [reset.log](../results/gke/e5/20261129T222421Z-021af08b/reset.log) · [final-capacity.csv](../results/gke/e5/20261129T222421Z-021af08b/final-capacity.csv) · [final-managed-group.json](../results/gke/e5/20261129T222421Z-021af08b/final-managed-group.json) · [final-managed-instances.json](../results/gke/e5/20261129T222421Z-021af08b/final-managed-instances.json)

## Write-up number index

Every number in README.md, docs/results.md and docs/blog.md, with its source. Check is empty when the value appears literally in the source; otherwise it names how the value is derived. Rows marked "not a result" are configuration defaults, API status codes or job IDs.

| Value | Meaning | Source | Check |
|---|---|---|---|
| 0 | lost, duplicates, dead jobs in GKE E3 | `results/gke/e3/kill/20261129T213512Z-e316b3d2/outcome.json` |  |
| 1 | excluded E2b-stock attempt; 1 worker VM deleted | `results/gke/e2/summary.md` |  |
| 2 | Phase 1 runs (2 folders) | `results/local/phase1` | `count_dirs` |
| 3 | local E1 accepted runs (3 folders); GKE E3 scenarios; local smoke peak replicas | `results/local/e1` | `count_dirs` |
| 3.39 | stock Ollama image size in GB | `results/gke/images/93de1c8d6449-20261129193412/images.json` | `3392767881/1e9` |
| 4 | local E1 attempts (3 accepted + 1 rejected) | `results/local/e1-rejected` | `count_dirs+3` |
| 4.5 | E2a vs E1 median change, percent | `results/gke/e2/summary.md` | `(194981-186156)/194981*100` |
| 5 | accepted runs per GKE E1/E2 variant | `results/gke/e2/summary.md` |  |
| 6 | E2b-stock attempts | `results/gke/e2/summary.md` |  |
| 25 | worker pods force-deleted in GKE E3 kill | `results/gke/e3/kill/20261129T213512Z-e316b3d2/actions.json` | `len_json` |
| 30 | SYNC_TIMEOUT default seconds (config, not a result) | `crates/common/src/config.rs` |  |
| 32 | token cap in GKE E3 | `results/gke/e3/kill/20261129T213512Z-e316b3d2/settings.json` |  |
| 42 | seed | `results/gke/e3/kill/20261129T213512Z-e316b3d2/settings.json` |  |
| 42.9 | E2b-baked vs E1 median reduction, percent | `results/gke/e2/summary.md` | `(194981-111325)/194981*100` |
| 50 | jobs per E5 burst; local smoke jobs | `results/gke/e5/20261129T222421Z-021af08b/settings.json` |  |
| 100 | jobs per Phase 1 run | `results/local/phase1/20261129T063527Z-73bd799e/outcome.json` |  |
| 200 | jobs per E3 scenario | `results/gke/e3/kill/20261129T213512Z-e316b3d2/outcome.json` |  |
| 202 | HTTP status for accepted job (API, not a result) | `crates/gateway/src` | `http:ACCEPTED` |
| 429 | HTTP status for full queue (API, not a result) | `crates/gateway/src` | `http:TOO_MANY_REQUESTS` |
| 600 | E5 idle seconds; also 3 x 200 E3 jobs | `results/gke/e5/20261129T222421Z-021af08b/settings.json` |  |
| 6379 / 8080 | Local Redis and gateway default ports in the development example | `crates/common/src/config.rs` | Configuration defaults |
| 1000 | MAX_QUEUE default (config, not a result) | `crates/common/src/config.rs` |  |
| 2115 | local smoke KEDA activation ms | `results/local/smoke/20261129T064354Z-70dc6f24/outcome.json` |  |
| 2512 | E2a backend ready to first token median ms | `results/gke/e2/summary.md` |  |
| 2703 | E1 backend ready to first token median ms | `results/gke/e2/summary.md` |  |
| 4829 | E2b-stock image pull median ms | `results/gke/e2/summary.md` |  |
| 4881 | E2b-stock backend ready to first token median ms | `results/gke/e2/summary.md` |  |
| 6120 | local E1 median ms | `results/local/e1/20261129T065502Z-01e18022/outcome.json` |  |
| 6541 | local E1 max ms | `results/local/e1/20261129T065411Z-941968b0/outcome.json` |  |
| 7415 | E2a model load median ms | `results/gke/e2/summary.md` |  |
| 7701 | E2b-baked image pull median ms | `results/gke/e2/summary.md` |  |
| 9818 | E2b-baked backend ready to first token median ms | `results/gke/e2/summary.md` |  |
| 13379 | E2b-baked model load median ms | `results/gke/e2/summary.md` |  |
| 15917 | E1 model load median ms | `results/gke/e2/summary.md` |  |
| 29704 | E2b-stock model load median ms | `results/gke/e2/summary.md` |  |
| 41806 | E5 warm TTFT p50 ms | `results/gke/e5/20261129T222421Z-021af08b/summary.json` |  |
| 64000 | E1 and E2a node provisioning median ms | `results/gke/e2/summary.md` |  |
| 68000 | E2b node provisioning median ms | `results/gke/e2/summary.md` |  |
| 78051.45 | E5 warm TTFT p95 ms | `results/gke/e5/20261129T222421Z-021af08b/summary.json` |  |
| 94352 | E1 image pull median ms | `results/gke/e2/summary.md` |  |
| 100000 | STREAM_MAXLEN default (config, not a result) | `crates/common/src/config.rs` | `literal:100_000` |
| 100631 | E2a image pull median ms | `results/gke/e2/summary.md` |  |
| 111325 | E2b-baked enqueue to first token median ms | `results/gke/e2/summary.md` |  |
| 115705 | E2b-stock enqueue to first token median ms | `results/gke/e2/summary.md` |  |
| 117277 | E2b-stock enqueue to first token max ms | `results/gke/e2/summary.md` |  |
| 150544 | E2b-baked enqueue to first token max ms | `results/gke/e2/summary.md` |  |
| 186156 | E2a enqueue to first token median ms | `results/gke/e2/summary.md` |  |
| 193067 | excluded E2b-stock attempt ms | `results/gke/e2/summary.md` |  |
| 194981 | E1 enqueue to first token median ms | `results/gke/e2/summary.md` |  |
| 197584 | E1 enqueue to first token max ms | `results/gke/e2/summary.md` |  |
| 211441 | E2a enqueue to first token max ms | `results/gke/e2/summary.md` |  |
| 242158 | E5 cold TTFT p50 ms | `results/gke/e5/20261129T222421Z-021af08b/summary.json` |  |
| 271144.1 | E5 cold TTFT p95 ms | `results/gke/e5/20261129T222421Z-021af08b/summary.json` |  |
| 15107186 | CARC job ID (not a result) | `docs/carc_report.md` |  |
| 15107187 | CARC job ID (not a result) | `docs/carc_report.md` |  |
| 30767287 | gateway image compressed bytes | `results/gke/images/93de1c8d6449-20261129193412/images.json` |  |
| 31410999 | worker image compressed bytes | `results/gke/images/93de1c8d6449-20261129193412/images.json` |  |
| 3392767881 | stock Ollama image compressed bytes | `results/gke/images/93de1c8d6449-20261129193412/images.json` |  |
| 3777858386 | baked Ollama image compressed bytes | `results/gke/images/93de1c8d6449-20261129193412/images.json` |  |
| 20261129193412 | GKE image tag suffix | `results/gke/images/93de1c8d6449-20261129193412/images.json` |  |

## Cloud Run GPU (L4)

Every Cloud Run number in README.md, docs/results.md and docs/blog.md. Paths are under `results/cloudrun-gpu/`. Check is empty when the value appears literally in the source; "truncated" means the doc shows a prefix of the stored value.

| Value | Meaning | Source | Check |
|---|---|---|---|
| 175764 / 157815 / 192122 | E1 enqueue to first token median / min / max (ms) | `results/cloudrun-gpu/e1/20261202T221242Z-76c10ec5/summary.json` |  |
| 173424 | E1 vLLM ready median (ms) | `results/cloudrun-gpu/e1/20261202T221242Z-76c10ec5/summary.json` |  |
| 5 of 7 | E1 valid of total trials | `results/cloudrun-gpu/e1/20261202T221242Z-76c10ec5/summary.json` |  |
| 60.20 / 62.33 / 30.7 / 4.0 / 38.49 | E1 vLLM download, model load, torch.compile, graph capture, engine init (s) | `results/cloudrun-gpu/e1/20261202T221242Z-76c10ec5/summary.json` | truncated |
| 149935 / 131817 / 189861 | E2c first token median / min / max (ms) | `results/cloudrun-gpu/e2c/20261203T013117Z-977fc07c/summary.json` |  |
| 147861 | E2c vLLM ready median (ms) | `results/cloudrun-gpu/e2c/20261203T013117Z-977fc07c/summary.json` |  |
| 2.0 | E2c engine init median (s) | `results/cloudrun-gpu/e2c/20261203T013117Z-977fc07c/summary.json` |  |
| 83755 / 14.73 | E6 qwen2.5-0.5b first token median (ms) / download (s) | `results/cloudrun-gpu/e6/20261203T015903Z-0ac62a2d/summary.json` | truncated |
| 128111 / 56.36 | E6 qwen2.5-1.5b first token median (ms) / download (s) | `results/cloudrun-gpu/e6/20261203T021431Z-c3211677/summary.json` | truncated |
| 200071 / 114.30 | E6 qwen2.5-7b-awq first token median (ms) / download (s) | `results/cloudrun-gpu/e6/20261203T024431Z-3ddd3435/summary.json` | 114.307136 truncated |
| 155269 / 159304 | E5 burst 1 p50 / p95 (ms) | `results/cloudrun-gpu/e5/20261203T030630Z-d8274296/summary.json` |  |
| 5222 / 9837 | E5 burst 2 p50 / p95 (ms) | `results/cloudrun-gpu/e5/20261203T030630Z-d8274296/summary.json` |  |
| 50 / 600 / 42 | E5 burst size, idle seconds, seed | `results/cloudrun-gpu/e5/20261203T030630Z-d8274296/settings.json` |  |
| 200 / 200 / 196 / 0 / 0 / 12 / 2 | E3 accepted, unique IDs, done, failed, dead, redelivered, replacements | `results/cloudrun-gpu/e3/20261203T032737Z-d5307591/summary.json` |  |
| 4 | E3 jobs still running at collection stop | `results/cloudrun-gpu/e3/20261203T032737Z-d5307591/jobs.csv` | count of status `running` |
| 49.5 / 169.6 / 574.4 / 934.2 | E7 eager tokens/s at concurrency 1 / 4 / 16 / 32 | `results/cloudrun-gpu/e7/20261203T035303Z-9a9d3b06/throughput.csv` |  |
| 83755 / 82082 / 110192 / 14.73 / 15.77 / 3 of 3 | E6 Qwen2.5-0.5B eager first token median / min / max (ms), download / model load medians (s), valid of trials | `results/cloudrun-gpu/e6/20261203T015903Z-0ac62a2d/summary.json` | seconds truncated |
| 128111 / 120346 / 146073 / 56.36 / 59.03 / 3 of 6 | E6 Qwen2.5-1.5B eager first token median / min / max (ms), download / model load medians (s), valid of trials | `results/cloudrun-gpu/e6/20261203T021431Z-c3211677/summary.json` | seconds truncated |
| 200071 / 171724 / 216010 / 114.30 / 116.89 / 3 of 3 | E6 Qwen2.5-7B-AWQ eager first token median / min / max (ms), download / model load medians (s), valid of trials | `results/cloudrun-gpu/e6/20261203T024431Z-3ddd3435/summary.json` | seconds truncated |
| 1 / 32 / 32 / 21089 / 37337 / 1927 / 38.918 / 49.5 | E7 eager concurrency 1: jobs, done, p50, p95 (ms), generated tokens, wall s, tokens/s | `results/cloudrun-gpu/e7/20261203T035303Z-9a9d3b06/throughput.csv` | tokens 1927.0 in source |
| 4 / 32 / 32 / 6570 / 11358 / 1937 / 11.422 / 169.6 | E7 eager concurrency 4: same columns | `results/cloudrun-gpu/e7/20261203T035303Z-9a9d3b06/throughput.csv` | tokens 1937.0 in source |
| 16 / 64 / 64 / 3138 / 5223 / 3347 / 5.827 / 574.4 | E7 eager concurrency 16: same columns | `results/cloudrun-gpu/e7/20261203T035303Z-9a9d3b06/throughput.csv` | tokens 3347.0 in source |
| 32 / 128 / 128 / 3015 / 5289 / 6287 / 6.73 / 934.2 | E7 eager concurrency 32: same columns | `results/cloudrun-gpu/e7/20261203T035303Z-9a9d3b06/throughput.csv` | tokens 6287.0 in source |
| 128 | E7 max tokens per job | `results/cloudrun-gpu/e7/20261203T035303Z-9a9d3b06/settings.json` |  |
| 21 of 32 / 990543 | invalid non-eager E7: done at concurrency 1, p95 at concurrency 4 (ms) | `results/cloudrun-gpu/e7/20261203T040032Z-143e1a77/throughput.csv` |  |
| 21267 / 5.908 / 8.39 / 12.48 / 31622 | E4 billable s, GPU-hours, computed USD scale-to-zero, computed USD always-on, wall s | `results/cloudrun-gpu/e4/20261203T044702Z-22ee8895/billing.json` | truncated; computed, not billed |
| 0.0001867 / 0.000018 / 0.000002 | list prices: L4 per s, per vCPU-second, per GiB-second | [Cloud Run list price](https://cloud.google.com/run/pricing), fetched 2026-12-02 | not a result |
| 1x L4, 8 vCPU, 32 GiB, min 0, max 1, 15 s, 2 s, 128 tokens | service and protocol settings | `tools/cloudrun_bench.py` | not a result |
| 157815 to 189861 | E1/E2c range intersection (ms) | `results/cloudrun-gpu/e1/20261202T221242Z-76c10ec5/summary.json`, `results/cloudrun-gpu/e2c/20261203T013117Z-977fc07c/summary.json` | maximum of minima and minimum of maxima |
| 2 / 2377 | E1 excluded trial ID / ms the instance started before enqueue | `results/cloudrun-gpu/e1/20261202T221242Z-76c10ec5/trials.csv` | enqueue minus instance start for trial 2 |
| 5 | E1 excluded trial ID with no fresh startup marker or first token | `results/cloudrun-gpu/e1/20261202T221242Z-76c10ec5/trial-5-logs.json`, `results/cloudrun-gpu/e1/20261202T221242Z-76c10ec5/trials.csv` | previous instance shutdown and still running at collection |
| 200 / 200 / 0 / 0 / 0 / 0 / 42 / 2 | E3 rerun accepted / done / unresolved / lost / failed / dead / redelivered / replacements | `results/cloudrun-gpu/e3/20261203T060500Z-febab646/summary.json` |  |
| 200 / 0 | E3 rerun Redis job hashes found / duplicate completions | `results/cloudrun-gpu/e3/20261203T060500Z-febab646/duplicates.json` | no exported worker metric series |
| 0 | E3 original missing job hashes | `results/cloudrun-gpu/e3/20261203T032737Z-d5307591/summary.json` | lost field |
| 50 of 50 / 50 of 50 | E5 completions for the two bursts | `results/cloudrun-gpu/e5/20261203T030630Z-d8274296/summary.json` |  |
| 10 minutes | Cloud Run maximum idle retention for GPU instances | [Cloud Run autoscaling](https://docs.cloud.google.com/run/docs/about-instance-autoscaling#idle-instances-and-minimizing-cold-starts) | documented service behavior |
| 27 of 50 / 45 of 50 | Excluded E5b attempt, completed jobs per burst | `results/cloudrun-gpu/e5b/20261203T060504Z-c263bdcf/summary.json` |  |
| 47 | Excluded E5b attempt, missing-token-file errors | `results/cloudrun-gpu/e5b/20261203T060504Z-c263bdcf/worker.log` | count of `bearer token: No such file or directory` |
| 31622.304 / 21267.452 | E4 full session wall seconds / billable instance seconds | `results/cloudrun-gpu/e4/20261203T044702Z-22ee8895/billing.json` | billable rounded to milliseconds |
| 770.321 / 680.628 / 0.189 / 0.27 / 0.30 | E4 E5 window wall seconds / billable instance seconds / GPU hours / computed scale to zero USD / computed always on USD | `results/cloudrun-gpu/e4/20261203T060523Z-99dd8252/billing.json` | billable rounded to milliseconds |
| v0.10.2 / Qwen2.5-1.5B-Instruct / fp16 | Cloud Run runtime and cold-start model | `results/cloudrun-gpu/e1/20261202T221242Z-76c10ec5/settings.json` | dtype float16 in vLLM arguments |
| 3 per size | E6 accepted trials for each measured model | `results/cloudrun-gpu/e6/20261203T015903Z-0ac62a2d/summary.json`, `results/cloudrun-gpu/e6/20261203T021431Z-c3211677/summary.json`, `results/cloudrun-gpu/e6/20261203T024431Z-3ddd3435/summary.json` |  |
| 429 | Hugging Face weight download and Cloud Run cold-start rejection status codes | `results/cloudrun-gpu/e1-rejected/20261202T202826Z-5bbf64c1/trial-0-logs.json`, `results/cloudrun-gpu/e1-rejected/20261202T205131Z-059f7c6f/REJECTED.txt` |  |
| 500 | Cloud Run cold-start rejection after the scaling switch | `results/cloudrun-gpu/e1-rejected/20261202T214250Z-69929901/REJECTED.txt` |  |
| 4 GiB | E2a per-instance in-memory file cache limit | `tools/cloudrun_bench.py` | configured as 4Gi |
| 175764 / 157815 / 192122 / 5 of 7 / europe-west1 | E1 · Hugging Face, default median / min / max (ms) / valid trials / region | `results/cloudrun-gpu/cold-comparison/20261203T194201Z-da9784af/summary.json`, `results/cloudrun-gpu/e1/20261202T221242Z-76c10ec5/summary.json` |  |
| 165066 / 159001 / 173585 / 5 of 7 / europe-west1 | E2a · GCS volume, default median / min / max (ms) / valid trials / region | `results/cloudrun-gpu/cold-comparison/20261203T194201Z-da9784af/summary.json`, `results/cloudrun-gpu/e2a/20261203T182425Z-4bb47f59/summary.json` |  |
| 125579 / 123564 / 127333 / 5 of 7 / europe-west1 | E2a · GCS volume, eager median / min / max (ms) / valid trials / region | `results/cloudrun-gpu/cold-comparison/20261203T194201Z-da9784af/summary.json`, `results/cloudrun-gpu/e2a/20261203T190301Z-699f8b80/summary.json` |  |
| 106946 / 102855 / 143138 / 5 of 7 / europe-west1 | E2b · Baked image, default median / min / max (ms) / valid trials / region | `results/cloudrun-gpu/cold-comparison/20261203T194201Z-da9784af/summary.json`, `results/cloudrun-gpu/e2b/20261203T183043Z-4bbb33e5/summary.json` |  |
| 68979 / 67135 / 69010 / 5 of 6 / europe-west1 | E2b · Baked image, eager median / min / max (ms) / valid trials / region | `results/cloudrun-gpu/cold-comparison/20261203T194201Z-da9784af/summary.json`, `results/cloudrun-gpu/e2b-eager/20261203T184913Z-9b27ef64/summary.json` |  |
| 149935 / 131817 / 189861 / 5 of 5 / europe-west1 | E2c · Hugging Face, eager median / min / max (ms) / valid trials / region | `results/cloudrun-gpu/cold-comparison/20261203T194201Z-da9784af/summary.json`, `results/cloudrun-gpu/e2c/20261203T013117Z-977fc07c/summary.json` |  |
| 159001 to 173585 / 159001 to 173585 / 123564 to 127333 / 131817 to 143138 | Other overlapping cold-start ranges (ms) | `results/cloudrun-gpu/cold-comparison/20261203T194201Z-da9784af/summary.json` | See the paired setups in the source |
| 3098955668 / 83.156 / 61.071 | E2a regional weight copy size (bytes) / download and upload elapsed (s) / upload step (s) | `results/cloudrun-gpu/setup/e2a-20261203T181552Z-85340256/artifact.json` | seconds rounded to milliseconds |
| 16319122078 / sha256:adbd547cb17d4204121a8c96e9ce3c5e82a659a7a7ed37e346855070436941aa | E2b Artifact Registry image bytes / digest | `results/cloudrun-gpu/setup/e2b-20261203T183035Z-9e8e02cb/registry-size.json` |  |
| 1200 / 42 / 50 / 32 | E5b idle seconds / seed / jobs per burst / max tokens | `results/cloudrun-gpu/e5b/20261203T181328Z-ad410d8c/settings.json` |  |
| 50 of 50 / 143655 / 147892 / 50 of 50 / 135251 / 140576 | E5b completed jobs and p50 / p95 (ms) for each burst | `results/cloudrun-gpu/e5b/20261203T181328Z-ad410d8c/summary.json` |  |
| 1489.833 / 822.915 / 0.229 / 0.32 / 0.59 | E4 E5b window wall seconds / billable seconds / GPU hours / scale to zero USD / always on USD | `results/cloudrun-gpu/e4/20261203T184604Z-e796496d/billing.json` | seconds rounded to milliseconds |
| 36235.249 / 10.065 / 14.30 | All Cloud Run sessions, billable instance seconds / GPU hours / estimated USD | `results/cloudrun-gpu/accounting/20261203T194533Z-2872acb3/billing.json` | seconds rounded to milliseconds |
| 0 / 0 / 0 | Prefixed services / buckets / repositories left after teardown | `results/cloudrun-gpu/teardown/20261203T194207Z-373b5d40/proof.txt` |  |
| 183216 / 197584 | GKE E1 enqueue to first token min / max (ms) | `results/gke/e2/summary.md` | min and max of the 5 passed E1 rows |
| 183527 / 211441 | GKE E2a enqueue to first token min / max (ms) | `results/gke/e2/summary.md` | min and max of the 5 passed E2a rows |
| 108336 / 117277 / 5 of 6 | GKE E2b-stock enqueue to first token min / max (ms), passed of attempts | `results/gke/e2/summary.md` | min and max of the 5 passed E2b-stock rows |
| 97214 / 150544 | GKE E2b-baked enqueue to first token min / max (ms) | `results/gke/e2/summary.md` | min and max of the 5 passed E2b-baked rows |
| 60.8 | Cloud Run E1 to E2b eager median cut, percent | `results/cloudrun-gpu/e1/20261202T221242Z-76c10ec5/summary.json`, `results/cloudrun-gpu/e2b-eager/20261203T184913Z-9b27ef64/summary.json` | `(175764-68979)/175764*100` |
| 800 | jobs lost-checked across GKE E3 (3 x 200) and the Cloud Run E3 rerun (200); 0 lost | `results/gke/e3/kill/20261129T213512Z-e316b3d2/outcome.json`, `results/gke/e3/scaledown/20261129T215402Z-bde4c773/outcome.json`, `results/gke/e3/node-delete/20261129T220907Z-3c7a9f4d/outcome.json`, `results/cloudrun-gpu/e3/20261203T060500Z-febab646/summary.json` | `3*200+200` |
| 16.3 | E2b baked Cloud Run image size, GB | `results/cloudrun-gpu/setup/e2b-20261203T183035Z-9e8e02cb/registry-size.json` | `16319122078/1e9` |
| 8 / 8 | GKE KEDA lagCount / pendingEntriesCount targets | `results/gke/e3/kill/20261129T213512Z-e316b3d2/settings.json` | configuration, not a result |
