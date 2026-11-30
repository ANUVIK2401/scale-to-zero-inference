# GKE cold-start comparison

E1 and E2b-stock use the stock Ollama image and fetch the model at startup. E2a and E2b-baked use the baked model image. Both E2b variants have Image streaming enabled on the worker pool and start from zero worker nodes. [Image digests](../images/93de1c8d6449-20261129193412/images.json)

Each cell shows median / maximum in milliseconds across accepted runs. Reported image pull sums Kubernetes Pulled durations for the worker pod. Image streaming can defer reads into container startup and inference. The scheduling-to-start interval includes the Ollama image pull and work before the container starts. Enqueue-to-first-token captures these effects together. The pod creation and activation timestamps can differ in precision. A negative difference reflects the recorded timestamps.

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

## Attempts

E2b acceptance required a complete profiler run and a GKE node event confirming streaming for the Ollama image.

| Variant | Attempts | Passed | Failed or excluded |
|---|---:|---:|---:|
| E1 | 5 | 5 | 0 |
| E2a | 5 | 5 | 0 |
| E2b-stock | 6 | 5 | 1 |
| E2b-baked | 5 | 5 | 0 |

| Variant | Run | Result | Enqueue to first token (ms) | Evidence |
|---|---|---|---:|---|
| E1 | 20261129T201907Z-7a371bea | Passed | 194981 | [Outcome](../e1/20261129T201907Z-7a371bea/outcome.json) · [Phases](../e1/20261129T201907Z-7a371bea/phases.csv) · [Pod events](../e1/20261129T201907Z-7a371bea/events.json) |
| E1 | 20261129T202343Z-990d29d0 | Passed | 185675 | [Outcome](../e1/20261129T202343Z-990d29d0/outcome.json) · [Phases](../e1/20261129T202343Z-990d29d0/phases.csv) · [Pod events](../e1/20261129T202343Z-990d29d0/events.json) |
| E1 | 20261129T202808Z-13148c9a | Passed | 197584 | [Outcome](../e1/20261129T202808Z-13148c9a/outcome.json) · [Phases](../e1/20261129T202808Z-13148c9a/phases.csv) · [Pod events](../e1/20261129T202808Z-13148c9a/events.json) |
| E1 | 20261129T203251Z-a6a99044 | Passed | 183216 | [Outcome](../e1/20261129T203251Z-a6a99044/outcome.json) · [Phases](../e1/20261129T203251Z-a6a99044/phases.csv) · [Pod events](../e1/20261129T203251Z-a6a99044/events.json) |
| E1 | 20261129T203718Z-f58c0564 | Passed | 195694 | [Outcome](../e1/20261129T203718Z-f58c0564/outcome.json) · [Phases](../e1/20261129T203718Z-f58c0564/phases.csv) · [Pod events](../e1/20261129T203718Z-f58c0564/events.json) |
| E2a | 20261129T204200Z-ac05e175 | Passed | 183527 | [Outcome](baked/20261129T204200Z-ac05e175/outcome.json) · [Phases](baked/20261129T204200Z-ac05e175/phases.csv) · [Pod events](baked/20261129T204200Z-ac05e175/events.json) |
| E2a | 20261129T204634Z-d9131a05 | Passed | 186156 | [Outcome](baked/20261129T204634Z-d9131a05/outcome.json) · [Phases](baked/20261129T204634Z-d9131a05/phases.csv) · [Pod events](baked/20261129T204634Z-d9131a05/events.json) |
| E2a | 20261129T205109Z-1ff33daf | Passed | 185986 | [Outcome](baked/20261129T205109Z-1ff33daf/outcome.json) · [Phases](baked/20261129T205109Z-1ff33daf/phases.csv) · [Pod events](baked/20261129T205109Z-1ff33daf/events.json) |
| E2a | 20261129T205542Z-9105ca99 | Passed | 192158 | [Outcome](baked/20261129T205542Z-9105ca99/outcome.json) · [Phases](baked/20261129T205542Z-9105ca99/phases.csv) · [Pod events](baked/20261129T205542Z-9105ca99/events.json) |
| E2a | 20261129T210019Z-b067301c | Passed | 211441 | [Outcome](baked/20261129T210019Z-b067301c/outcome.json) · [Phases](baked/20261129T210019Z-b067301c/phases.csv) · [Pod events](baked/20261129T210019Z-b067301c/events.json) |
| E2b-stock | 20261129T232426Z-88201867 | Excluded, image import in progress and pull fell back | 193067 | [Outcome](streaming-stock/20261129T232426Z-88201867/outcome.json) · [Phases](streaming-stock/20261129T232426Z-88201867/phases.csv) · [Pod events](streaming-stock/20261129T232426Z-88201867/events.json) · [Attempt](streaming-stock/20261129T232426Z-88201867/attempt.json) · [Streaming](streaming-stock/20261129T232426Z-88201867/streaming-events.json) · [Before](streaming-stock/20261129T232426Z-88201867/preflight-capacity.json) · [After reset](streaming-stock/20261129T232426Z-88201867/post-reset-capacity.json) · [Reset](streaming-stock/20261129T232426Z-88201867/reset.json) · [Pool config](streaming-stock/20261129T232426Z-88201867/pool-config.json) |
| E2b-stock | 20261129T232904Z-5aa52ca2 | Passed | 116383 | [Outcome](streaming-stock/20261129T232904Z-5aa52ca2/outcome.json) · [Phases](streaming-stock/20261129T232904Z-5aa52ca2/phases.csv) · [Pod events](streaming-stock/20261129T232904Z-5aa52ca2/events.json) · [Attempt](streaming-stock/20261129T232904Z-5aa52ca2/attempt.json) · [Streaming](streaming-stock/20261129T232904Z-5aa52ca2/streaming-events.json) · [Before](streaming-stock/20261129T232904Z-5aa52ca2/preflight-capacity.json) · [After reset](streaming-stock/20261129T232904Z-5aa52ca2/post-reset-capacity.json) · [Reset](streaming-stock/20261129T232904Z-5aa52ca2/reset.json) |
| E2b-stock | 20261129T233234Z-6820d3eb | Passed | 117277 | [Outcome](streaming-stock/20261129T233234Z-6820d3eb/outcome.json) · [Phases](streaming-stock/20261129T233234Z-6820d3eb/phases.csv) · [Pod events](streaming-stock/20261129T233234Z-6820d3eb/events.json) · [Attempt](streaming-stock/20261129T233234Z-6820d3eb/attempt.json) · [Streaming](streaming-stock/20261129T233234Z-6820d3eb/streaming-events.json) · [Before](streaming-stock/20261129T233234Z-6820d3eb/preflight-capacity.json) · [After reset](streaming-stock/20261129T233234Z-6820d3eb/post-reset-capacity.json) · [Reset](streaming-stock/20261129T233234Z-6820d3eb/reset.json) |
| E2b-stock | 20261129T233606Z-3d56c099 | Passed | 115433 | [Outcome](streaming-stock/20261129T233606Z-3d56c099/outcome.json) · [Phases](streaming-stock/20261129T233606Z-3d56c099/phases.csv) · [Pod events](streaming-stock/20261129T233606Z-3d56c099/events.json) · [Attempt](streaming-stock/20261129T233606Z-3d56c099/attempt.json) · [Streaming](streaming-stock/20261129T233606Z-3d56c099/streaming-events.json) · [Before](streaming-stock/20261129T233606Z-3d56c099/preflight-capacity.json) · [After reset](streaming-stock/20261129T233606Z-3d56c099/post-reset-capacity.json) · [Reset](streaming-stock/20261129T233606Z-3d56c099/reset.json) |
| E2b-stock | 20261129T233930Z-b1bc803a | Passed | 115705 | [Outcome](streaming-stock/20261129T233930Z-b1bc803a/outcome.json) · [Phases](streaming-stock/20261129T233930Z-b1bc803a/phases.csv) · [Pod events](streaming-stock/20261129T233930Z-b1bc803a/events.json) · [Attempt](streaming-stock/20261129T233930Z-b1bc803a/attempt.json) · [Streaming](streaming-stock/20261129T233930Z-b1bc803a/streaming-events.json) · [Before](streaming-stock/20261129T233930Z-b1bc803a/preflight-capacity.json) · [After reset](streaming-stock/20261129T233930Z-b1bc803a/post-reset-capacity.json) · [Reset](streaming-stock/20261129T233930Z-b1bc803a/reset.json) |
| E2b-stock | 20261129T234305Z-28c45de1 | Passed | 108336 | [Outcome](streaming-stock/20261129T234305Z-28c45de1/outcome.json) · [Phases](streaming-stock/20261129T234305Z-28c45de1/phases.csv) · [Pod events](streaming-stock/20261129T234305Z-28c45de1/events.json) · [Attempt](streaming-stock/20261129T234305Z-28c45de1/attempt.json) · [Streaming](streaming-stock/20261129T234305Z-28c45de1/streaming-events.json) · [Before](streaming-stock/20261129T234305Z-28c45de1/preflight-capacity.json) · [After reset](streaming-stock/20261129T234305Z-28c45de1/post-reset-capacity.json) · [Reset](streaming-stock/20261129T234305Z-28c45de1/reset.json) |
| E2b-baked | 20261129T234628Z-2b3ad3f0 | Passed | 150544 | [Outcome](streaming-baked/20261129T234628Z-2b3ad3f0/outcome.json) · [Phases](streaming-baked/20261129T234628Z-2b3ad3f0/phases.csv) · [Pod events](streaming-baked/20261129T234628Z-2b3ad3f0/events.json) · [Attempt](streaming-baked/20261129T234628Z-2b3ad3f0/attempt.json) · [Streaming](streaming-baked/20261129T234628Z-2b3ad3f0/streaming-events.json) · [Before](streaming-baked/20261129T234628Z-2b3ad3f0/preflight-capacity.json) · [After reset](streaming-baked/20261129T234628Z-2b3ad3f0/post-reset-capacity.json) · [Reset](streaming-baked/20261129T234628Z-2b3ad3f0/reset.json) |
| E2b-baked | 20261129T235033Z-f19cd7f3 | Passed | 111325 | [Outcome](streaming-baked/20261129T235033Z-f19cd7f3/outcome.json) · [Phases](streaming-baked/20261129T235033Z-f19cd7f3/phases.csv) · [Pod events](streaming-baked/20261129T235033Z-f19cd7f3/events.json) · [Attempt](streaming-baked/20261129T235033Z-f19cd7f3/attempt.json) · [Streaming](streaming-baked/20261129T235033Z-f19cd7f3/streaming-events.json) · [Before](streaming-baked/20261129T235033Z-f19cd7f3/preflight-capacity.json) · [After reset](streaming-baked/20261129T235033Z-f19cd7f3/post-reset-capacity.json) · [Reset](streaming-baked/20261129T235033Z-f19cd7f3/reset.json) |
| E2b-baked | 20261129T235358Z-d2e06b82 | Passed | 97214 | [Outcome](streaming-baked/20261129T235358Z-d2e06b82/outcome.json) · [Phases](streaming-baked/20261129T235358Z-d2e06b82/phases.csv) · [Pod events](streaming-baked/20261129T235358Z-d2e06b82/events.json) · [Attempt](streaming-baked/20261129T235358Z-d2e06b82/attempt.json) · [Streaming](streaming-baked/20261129T235358Z-d2e06b82/streaming-events.json) · [Before](streaming-baked/20261129T235358Z-d2e06b82/preflight-capacity.json) · [After reset](streaming-baked/20261129T235358Z-d2e06b82/post-reset-capacity.json) · [Reset](streaming-baked/20261129T235358Z-d2e06b82/reset.json) |
| E2b-baked | 20261129T235711Z-b59407e1 | Passed | 123245 | [Outcome](streaming-baked/20261129T235711Z-b59407e1/outcome.json) · [Phases](streaming-baked/20261129T235711Z-b59407e1/phases.csv) · [Pod events](streaming-baked/20261129T235711Z-b59407e1/events.json) · [Attempt](streaming-baked/20261129T235711Z-b59407e1/attempt.json) · [Streaming](streaming-baked/20261129T235711Z-b59407e1/streaming-events.json) · [Before](streaming-baked/20261129T235711Z-b59407e1/preflight-capacity.json) · [After reset](streaming-baked/20261129T235711Z-b59407e1/post-reset-capacity.json) · [Reset](streaming-baked/20261129T235711Z-b59407e1/reset.json) |
| E2b-baked | 20261130T000044Z-8072e39a | Passed | 107798 | [Outcome](streaming-baked/20261130T000044Z-8072e39a/outcome.json) · [Phases](streaming-baked/20261130T000044Z-8072e39a/phases.csv) · [Pod events](streaming-baked/20261130T000044Z-8072e39a/events.json) · [Attempt](streaming-baked/20261130T000044Z-8072e39a/attempt.json) · [Streaming](streaming-baked/20261130T000044Z-8072e39a/streaming-events.json) · [Before](streaming-baked/20261130T000044Z-8072e39a/preflight-capacity.json) · [After reset](streaming-baked/20261130T000044Z-8072e39a/post-reset-capacity.json) · [Reset](streaming-baked/20261130T000044Z-8072e39a/reset.json) |

E2b-baked run 20261129T234628Z-2b3ad3f0 reported image import in progress, then confirmed streaming before Ollama started. [Node events](streaming-baked/20261129T234628Z-2b3ad3f0/streaming-events.json)

The stock image was restored, with zero desired replicas, ready replicas, worker pods, and worker nodes. [Final capacity](streaming-baked/20261130T000044Z-8072e39a/final-capacity.json) · [Final node list](streaming-baked/20261130T000044Z-8072e39a/final-nodes.txt) · [Worker VM list](streaming-baked/20261130T000044Z-8072e39a/final-managed-instances.json)
