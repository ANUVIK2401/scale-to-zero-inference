# CARC benchmark checks

| Scenario | Expected behavior |
|---|---|
| Transfer | Stage the pinned images and a matching Hugging Face snapshot on the transfer host. The two weight checksum manifests agree. |
| Startup | Three fresh vLLM processes per tier emit a health time and a first-token time. A metadata-only event does not count as a token. If health took 2 seconds and the token arrived at 3 seconds, health-to-token equals 1 second. |
| Node-local copy | Record the scratch-to-`/tmp` copy interval separately. The first-token measurement starts with process launch. |
| Load | 200 requests with seed 42 split into 100 before the engine is ready and 100 after the idle interval. An odd input of 3 splits into 2 and 1. The same seed generates the same prompts. |
| Tracking | Each accepted ID is unique. A missing ID, unfinished request, or failed job appears explicitly in the results. Duplicate IDs fail the run. |
| GPU trace | Multiply each valid sample interval by the ending sample's utilization fraction. A 1-second interval at 50% and a 1-second interval at 0% yield 0.5 GPU busy seconds. A 7-second gap is excluded and counted. |
| Batch guardrails | Both jobs request one supported GPU on `gpu`. Dry-run prints commands without performing transfers, touching results, or allocating GPUs. |
