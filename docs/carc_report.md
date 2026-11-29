# W3 CARC GPU report

## Discovery and run plan

| Item | Observed |
|---|---|
| Login and transfer hosts | `discovery2.hpc.usc.edu` and `hpc-transfer1` |
| Slurm association | `discovery\|xiangren_1987\|athota\|` from `sacctmgr show assoc` |
| GPU partition types | A100, A40, L40S, V100, P100 from `sinfo -p gpu` and `noderes -c -g` |
| Apptainer | `apptainer/1.5.5`, reported `1.5.5-1.el8` on both hosts |
| Project storage | `/project2/xiangren_1987/athota` |
| Scratch storage | `/scratch1/athota` |

CARC retired the original `/project` storage. The project tier uses the verified `/project2` successor. The login node has no `/project`, and the transfer host has an empty root-owned mountpoint. [CARC storage allocations](https://www.carc.usc.edu/user-guides/research-data-management/storage-allocations)

The job requests A100 first and can use A40 if required. vLLM v0.10.2 supports AWQ on Ampere and requires a newer architecture than V100 for AWQ. Apptainer and the pinned OCI and Hugging Face references are in [carc/config.sh](../carc/config.sh). [CARC Apptainer guide](https://www.carc.usc.edu/user-guides/hpc-systems/software/apptainer) · [vLLM quantization support](https://docs.vllm.ai/en/v0.10.2/features/quantization/) · [Qwen model card](https://huggingface.co/Qwen/Qwen3-8B-AWQ)

The model-load job will time fresh vLLM processes from spawn to HTTP health and to the first nonempty streamed token. Each tier gets three trials. The node-local tier records its copy separately. The E5 job will submit 200 seeded requests through the Rust gateway, track their terminal states and collect an NVIDIA GPU utilization trace.

## Inputs and local verification

- The Discovery inventory and module check are saved in [discovery.txt](../results/carc/setup/discovery.txt). The weights staged on `hpc-transfer1` match the upstream checksums for both safetensors shards and the LFS tokenizer. [Model checksum evidence](../results/carc/setup/model_verification.txt)
- `cargo zigbuild --locked --release --target x86_64-unknown-linux-musl -p gateway -p worker` produced static Linux x86-64 binaries. The repository's SDK path was absent, so the build and Rust tests used `SDKROOT="$(xcrun --show-sdk-path)"`. The transferred binaries ran their version checks on `hpc-transfer1`, and their SHA-256 hashes matched the local copies. [CARC binary verification](../results/carc/setup/binaries.txt)
- ShellCheck and Bash syntax checks passed for every shell and Slurm script. All shell and Python command-line entry points completed their dry runs. [CARC dry-run transcript](../results/carc/setup/dry_run.txt)
- The [CARC benchmark tests](../carc/test_bench.py) passed. The Python line coverage was 88% for GPU accounting, 90% for the load generator, and 86% for startup measurement using `python3 -m trace`. Mutation checks killed 33 of 46 mutations. Remaining mutations include readiness probes, argument boundaries, and process cleanup.
- A local smoke test exercised submission, streaming, and status polling through Redis and the actual Rust gateway and worker against an HTTP stub. It completed the configured burst before and after readiness with unique job IDs and final timestamps.
- The first Rust suite run with the installed SDK failed in the worker's existing retry test at [worker.rs](../crates/worker/tests/worker.rs#L191). The isolated retry test and a second full suite passed with Redis enabled. The cause of the intermittent failure remains unconfirmed. No Rust source changed.

## Measurement details

The tier name `project` means `/project2`. The node-local `/tmp` on Discovery is memory-backed according to CARC. Each vLLM launch uses a fresh process and separate runtime cache directory. OS and shared-filesystem caches can persist between trials, and the initial `/scratch1` copy can warm source pages. The runs measure cold process starts. The E5 GPU busy estimate weights observed sample intervals by NVIDIA-reported utilization, including backend startup and the idle interval. [CARC compute-node storage FAQ](https://www.carc.usc.edu/user-support/frequently-asked-questions.html#can-i-use-the-local-storage-on-a-compute-node)

## BLOCKED: CARC SSH connection dropped

The existing transfer connection broke while the vLLM image was being compressed. The setup and submission-monitor sessions both exited with SSH status 255. The monitor reported:

```text
mux_client_request_session: read from master failed: Broken pipe
ssh: connect to host hpc-transfer1.usc.edu port 22: Operation timed out
```

The last confirmed remote state was November 28 at 22:55:53 Pacific. Apptainer was writing a temporary SquashFS, and the final SIF directory was empty. The model snapshot and Rust binaries had already been transferred and verified. The remainder of the vLLM conversion and the Redis SIF pull are unverified.

Slurm accepted test-only submissions, with both A100 and A40 forecast for December 7. Those checks did not enqueue jobs. The submission monitor ended without returning either real job ID, before image readiness was confirmed. E1-C, E2-C, and E5 have no verified job runs, queue waits, or benchmark results to copy. [Slurm forecast transcript](../results/carc/setup/queue_forecast.txt)

The connection-drop instruction stopped the session before the commit.
