# W3 CARC GPU report

## Status

CARC job history (from docs/carc_report.md and the owner's Nov 29 notes):

| Job ID | Name | Partition | Submitted / moved | Last known state | Reason |
|---|---|---|---|---|---|
| 15093487 | model_load | debug (gpu:a40:1) | submitted 2026-11-29 10:42 PST | PENDING | ReqNodeNotAvail, UnavailableNodes:d05-[41-42] |
| 15093488 | vllm_e2e | debug (gpu:a40:1) | submitted 2026-11-29 10:42 PST | PENDING | Dependency (afterany:15093487) |
| 15107186 | model_load | gpu (A40) | moved from debug 2026-11-29 17:47 | not verified | owner-reported resubmission |
| 15107187 | vllm_e2e | gpu (A40) | moved from debug 2026-11-29 17:47 | not verified | owner-reported resubmission |

2026-12-01: `carc` alias failed to resolve and `carc-xfer` needed Duo (see docs/carc_report.md). 2026-12-02: `sacct` check not run (ssh not permitted in this session), so CARC was recorded as unreachable. No job was cancelled.

CARC state: runbook ready, not yet run. No benchmark results exist under results/carc/ (only setup/ evidence). The project is finished on GKE results; CARC GPU runs are optional.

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

## Previous blocker: CARC SSH connection dropped

The existing transfer connection broke while the vLLM image was being compressed. The setup and submission-monitor sessions both exited with SSH status 255. The monitor reported:

```text
mux_client_request_session: read from master failed: Broken pipe
ssh: connect to host hpc-transfer1.usc.edu port 22: Operation timed out
```

The last confirmed remote state was November 28 at 22:55:53 Pacific. Apptainer was writing a temporary SquashFS, and the final SIF directory was empty. The model snapshot and Rust binaries had already been transferred and verified. The remainder of the vLLM conversion and the Redis SIF pull are unverified.

Slurm accepted test-only submissions, with both A100 and A40 forecast for December 7. Those checks did not enqueue jobs. The submission monitor ended without returning either real job ID, before image readiness was confirmed. E1-C, E2-C, and E5 have no verified job runs, queue waits, or benchmark results to copy. [Slurm forecast transcript](../results/carc/setup/queue_forecast.txt)

The connection-drop instruction stopped that session before submission. The November 29 resume cleared the image blocker.

## November 29 resume

### Image verification

The vLLM SIF finished on `hpc-transfer1` on November 28 at 23:04 Pacific. On November 29, Apptainer `1.5.5-1.el8` listed its amd64 SquashFS and ran Python inside it, where the installed `vllm` version was `0.10.2`. Its runscript uses the OpenAI API server entry point. The Redis image was pulled from the digest in `carc/config.sh`. Apptainer listed its amd64 SquashFS, `redis-server --version` returned `7.4.6`, and the server returned `PONG` through a temporary Unix socket on the transfer host.

| SIF path | State | Bytes | SIF SHA-256 |
|---|---|---:|---|
| `/scratch1/athota/s2z-carc-w3/images/vllm-v0.10.2.sif` | Finished and verified | 10,455,011,328 | `e1f4ec5296a010ae26d82e63f6098d02282f9201a081a7b48b0effbab3a18018` |
| `/scratch1/athota/s2z-carc-w3/images/redis-7.4.6-alpine.sif` | Finished and verified | 16,846,848 | `497a4c2575093d4380ba262c726e1fb968e0a2ef30e22a6c8e3091969ca49e1e` |

The L40S is Ada (SM 8.9), and the vLLM v0.10.2 support matrix lists AWQ for Ada as well as Ampere. [vLLM hardware support](https://docs.vllm.ai/en/v0.10.2/features/quantization/#supported-hardware) · [NVIDIA compute capability](https://developer.nvidia.com/cuda/gpus)

### GPU forecasts and submissions

At 10:41 Pacific, `scontrol show reservation` listed only the inactive `tac450-tu` and `tac450-th` CPU reservations for December 1 and 3. `squeue --start -u athota` returned an empty queue. The `debug` partition advertised two A40 GPUs on `b11-09`. The 20-minute `sbatch --test-only` checks returned these forecasts for both scripts, with one GPU, eight CPUs, and 32 GB of host memory per job.

| Partition | GPU | Test-only start forecast (PST) | Node |
|---|---|---|---|
| `gpu` | A100 | 2026-12-07 16:53:58 | `b02-20` |
| `gpu` | A40 | 2026-12-07 15:46:35 | `b11-14` |
| `gpu` | L40S | 2026-12-07 17:31:28 | `b18-16` |
| `debug` | A40 | 2026-11-29 12:23:04 | `b11-09` |

On `debug`, test-only checks at 10, 15, 30, and 60 minutes gave the same start time for both scripts. The real jobs kept their one-hour limits and requested one A40 each. The deployed batch scripts, configuration, and Python helpers matched their local SHA-256 hashes.

| Job | Slurm ID | Submitted (PST) | Start forecast at submission |
|---|---|---|---|
| `model_load` | `15093487` | 2026-11-29 10:42:06 | Test-only 2026-11-29 12:23:04 PST. Live `squeue --start` showed `N/A` while pending for resources. |
| `vllm_e2e` | `15093488` | 2026-11-29 10:42:06 | Standalone test-only 2026-11-29 12:23:04 PST. Live `squeue --start` showed `N/A` with `afterany:15093487`. |

The E5 dependency serializes the two benchmarks on the debug node. The standalone forecast predates the dependency. Slurm will evaluate the E5 start after the model-load job exits.

At 10:42:37 PST, live `squeue --start` forecast `15093487` for 11:21:04 PST on `b11-09`. `15093488` still showed `N/A` with `Dependency`. A 10:42:50 PST test-only submission using the same `afterany:15093487` dependency estimated 12:53:04 PST for E5 on `b11-09`.

At 10:57:32 PST, the live model-load forecast was 11:30:00 PST and the live E5 forecast was still `N/A`. A test-only check with the same E5 dependency estimated 12:55:04 PST with either a 20-minute or a 60-minute limit.

At 11:12:33 PST, the live model-load forecast was 12:30:00 PST and the live E5 forecast was still `N/A`. A fresh test-only check estimated 13:24:04 PST for E5 with the dependency. Fresh model-load probes at 10, 20, and 60 minutes also returned the same time as each other.

At 11:44:14 PST, the live model-load job had a projected start of 17:40:00 PST and a projected wall-time end of 18:40:00 PST. E5 still showed `N/A` in the live queue. Its test-only probe with `afterany` alone returned a time before the live predecessor's forecast, so the E5 estimate uses an additional test-only `--begin` set to the predecessor's projected wall-time end. That probe returned 18:40:00 PST. The real E5 job has only the `afterany` dependency and is eligible when model load exits.

### Queue handoff

The last recorded `squeue --start` snapshot was 2026-11-29 12:25:54 PST. Polling stopped at the user's request. Both jobs were left queued.

| Job | Slurm ID | Partition | `--gres` | `--time` | Submitted (PST) | Last state | Reason | `squeue --start` (PST) | Dependency |
|---|---|---|---|---|---|---|---|---|---|
| `model_load` | `15093487` | `debug` | `gpu:a40:1` | `01:00:00` | 2026-11-29 10:42:06 | `PENDING` | `ReqNodeNotAvail, UnavailableNodes:d05-[41-42]` | 2026-11-29 17:40:00 on `b11-09` | None |
| `vllm_e2e` | `15093488` | `debug` | `gpu:a40:1` | `01:00:00` | 2026-11-29 10:42:06 | `PENDING` | `Dependency` | `N/A` | `afterany:15093487` |

### Result collection

After both jobs finish, run the collector from the checkout. The dry run prints the transfer mappings without opening SSH or creating result directories.

```bash
carc/collect_results.sh --dry-run 15093487 15093488
carc/collect_results.sh 15093487 15093488
```

The collector uses `ssh carc-xfer` and places the output in `results/carc/e1c/15093487/`, `results/carc/e2c/15093487/`, and `results/carc/e5/15093488/`. Each directory includes the corresponding Slurm output as `slurm.out`, even if the batch job failed before writing benchmark files. Identical reruns succeed and conflicting local results are preserved. Collection is pending job completion.

### Verification

The CARC Python benchmark suite passed all 20 tests. Shell syntax, dry runs, and ShellCheck passed. A repeat mutation check on cached copies killed 33 of 46 mutations. Python line coverage matched the previous check. The first `cargo test -q` run reproduced the missing SDK path in `.cargo/config.toml:5`. With `SDKROOT` set to the installed SDK and the cached test target reused, `cargo test -q` exited 0. Its worker integration result was `test result: ok. 4 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 18.04s`.

The collector passed Bash syntax, ShellCheck, and seven fixture tests with mock SSH and real tar archives. The tests cover dry run, all output mappings, retry, local conflicts, interrupted SSH after a complete archive, a failed benchmark with only Slurm output, and invalid job IDs. The dry-run test caught a mutation that enabled the transfer. The final `cargo test -q` run exited 0 with the installed SDK and reported `test result: ok. 4 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 18.05s` for the worker integration suite.

## December 1 scheduling check

**BLOCKED.** At about 10:02 PST, the `carc` alias exited with status 255 because `discovery.usc.edu` did not resolve. The `carc-xfer` alias reached the SSH server, which advertised Duo and returned `Permission denied (publickey,password)` in batch mode. No live reservation, partition, accounting, or queue output was available. The connection-loss rule stopped this check before any new submission, cancellation, or change to a queued job.

The last recorded jobs are the A40 debug jobs `15093487` and `15093488`. Their November 29 forecasts are in the queue handoff above. Their current state, any December 1 maintenance reservation, and all fresh 20-minute or debug forecasts remain unverified.

The pinned workload uses Qwen3-8B-AWQ. The vLLM v0.10.2 hardware matrix excludes AWQ on Volta (V100, compute capability 7.0). The older vLLM v0.8.5 installation guide lists V100 for general CUDA use. That hardware listing does not establish support for this AWQ checkpoint. The image and model pins were preserved. [vLLM v0.10.2 quantization matrix](https://docs.vllm.ai/en/v0.10.2/features/quantization/) · [vLLM v0.8.5 CUDA requirements](https://docs.vllm.ai/en/v0.8.5/getting_started/installation/gpu.html)
