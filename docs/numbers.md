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
