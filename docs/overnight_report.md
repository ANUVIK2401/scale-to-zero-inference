# W1 local overnight report

| Check | Outcome | Evidence |
|---|---|---|
| Phase 1 Compose | PASS. Ollama 0.30.10 with `qwen2.5:0.5b`. 100 of 100 jobs done, 0 lost, 0 duplicate completions. | [`results/local/phase1/20261129T063604Z-ce4f350d/settings.json`](../results/local/phase1/20261129T063604Z-ce4f350d/settings.json) and [`results/local/phase1/20261129T063604Z-ce4f350d/outcome.json`](../results/local/phase1/20261129T063604Z-ce4f350d/outcome.json) |
| Phase 2 kind smoke | PASS. All 50 jobs done with 0 lost. Ready replicas peaked at 3 and returned to zero. | [`results/local/smoke/20261129T064354Z-70dc6f24/outcome.json`](../results/local/smoke/20261129T064354Z-70dc6f24/outcome.json) and [`results/local/smoke/20261129T064354Z-70dc6f24/timeline.csv`](../results/local/smoke/20261129T064354Z-70dc6f24/timeline.csv) |
| Phase 2 E3 | PASS. Every accepted ID reached done in the worker deletion, forced scale-down, Redis restart, and long-job runs. | [E3 outcome table](../PROGRESS.md#e3-outcomes-filled-only-from-results-files) |
| Phase 3 monitoring | PASS. KEDA 2.18.3. kube-prometheus-stack 94.2.1. Gateway, worker, and simulator scrapes were up and Grafana loaded 9 panels. | [`results/local/observability/20261129T065042Z-5e7cc3db/settings.json`](../results/local/observability/20261129T065042Z-5e7cc3db/settings.json), [`results/local/observability/20261129T065042Z-5e7cc3db/pods-ready.txt`](../results/local/observability/20261129T065042Z-5e7cc3db/pods-ready.txt), [`results/local/observability/20261129T065042Z-5e7cc3db/prometheus-targets.json`](../results/local/observability/20261129T065042Z-5e7cc3db/prometheus-targets.json), and [`results/local/observability/20261129T065042Z-5e7cc3db/grafana-dashboard.json`](../results/local/observability/20261129T065042Z-5e7cc3db/grafana-dashboard.json) |
| Phase 3 profiler | PASS. 3 accepted local cold starts. | [`results/local/e1/20261129T065411Z-941968b0/outcome.json`](../results/local/e1/20261129T065411Z-941968b0/outcome.json), [`results/local/e1/20261129T065502Z-01e18022/outcome.json`](../results/local/e1/20261129T065502Z-01e18022/outcome.json), [`results/local/e1/20261129T065609Z-1065ac2c/outcome.json`](../results/local/e1/20261129T065609Z-1065ac2c/outcome.json) |
| Phase 3 warm/cold load | PASS. 10 warm and 10 cold jobs done. | [`results/local/e5/20261129T065419Z-93958811/outcome.json`](../results/local/e5/20261129T065419Z-93958811/outcome.json) and [`results/local/e5/20261129T065419Z-93958811/summary.json`](../results/local/e5/20261129T065419Z-93958811/summary.json) |
| Buildx | PASS. Both application images are loaded locally as `linux/amd64`. | [`results/local/images/20261129T065633Z-ec7812d2/images.txt`](../results/local/images/20261129T065633Z-ec7812d2/images.txt) |

## Recovery and measurements

- Compose Redis now stays on its private network. The first kind smoke run accepted no jobs after a submission timed out. The accepted retry ran after gateway health was verified. [`results/local/smoke/20261129T064233Z-f73f296b/submission_error.json`](../results/local/smoke/20261129T064233Z-f73f296b/submission_error.json).
- The forced scale-down used KEDA's pause-at-zero annotation. The Redis restart used the StatefulSet's AOF-backed volume. Surviving workers finished 179 jobs after the replacement Redis pod became Ready. [`results/local/e3/scaledown/20261129T064603Z-2048ffc7/actions.json`](../results/local/e3/scaledown/20261129T064603Z-2048ffc7/actions.json) and [`results/local/e3/redis/20261129T064719Z-f5ecf743/outcome.json`](../results/local/e3/redis/20261129T064719Z-f5ecf743/outcome.json).
- With only the lag trigger, the long job remained pending after the worker deployment reached zero. Restoring the pending-entry trigger recovered the same ID in 2 attempts. A fresh long job finished without interruption with both triggers enabled. [`results/local/e3/longjob/20261129T064832Z-a21b664b/outcome.json`](../results/local/e3/longjob/20261129T064832Z-a21b664b/outcome.json).
- Homebrew installed kind and Helm. It also installed Redis as a fallback while troubleshooting Docker port forwarding.
- The test suite uses a dedicated scratch Redis on DB 15. The worker now checks job state atomically at the start of an attempt and reconnects its blocking Redis connection after a disconnect. [`results/local/verification/20261129T065726Z-230ad76f/settings.json`](../results/local/verification/20261129T065726Z-230ad76f/settings.json).
- Cargo now uses the SDK selected by Xcode because the previously pinned SDK directory was gone.
- The first attempt at the final profile included a prior-run activation sample. The profiler now rejects activation before enqueue and the replacement passed. [`results/local/e1-rejected/20261129T065509Z-cfc80d45/rejection.json`](../results/local/e1-rejected/20261129T065509Z-cfc80d45/rejection.json).

| Cold to first token (ms) | Backend startup (ms) | Image pull (ms) | Source |
|---:|---:|---:|---|
| 6541 | 1537 | 0 | [`results/local/e1/20261129T065411Z-941968b0/outcome.json`](../results/local/e1/20261129T065411Z-941968b0/outcome.json) |
| 6120 | 1707 | 0 | [`results/local/e1/20261129T065502Z-01e18022/outcome.json`](../results/local/e1/20261129T065502Z-01e18022/outcome.json) |
| 2285 | 942 | 0 | [`results/local/e1/20261129T065609Z-1065ac2c/outcome.json`](../results/local/e1/20261129T065609Z-1065ac2c/outcome.json) |

| Burst | Job latency p50 (ms) | Job latency p95 (ms) | Source |
|---|---:|---:|---|
| warm | 1348.00 | 2292.05 | [`results/local/e5/20261129T065419Z-93958811/summary.json`](../results/local/e5/20261129T065419Z-93958811/summary.json) |
| cold | 5747.00 | 6628.35 | [`results/local/e5/20261129T065419Z-93958811/summary.json`](../results/local/e5/20261129T065419Z-93958811/summary.json) |

The warm/cold observation used 30.115 ready replica-seconds and 0 worker-pool node-seconds. [`results/local/e5/20261129T065419Z-93958811/summary.json`](../results/local/e5/20261129T065419Z-93958811/summary.json).

## Verification

- `make test` passed with `86 passed in 0.20s`. [`results/local/verification/20261129T065726Z-230ad76f/make-test.log`](../results/local/verification/20261129T065726Z-230ad76f/make-test.log).
- `cargo test -q` reported `test result: ok. 4 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 18.22s` for the worker integration suite. [`results/local/verification/20261129T065726Z-230ad76f/cargo-test.log`](../results/local/verification/20261129T065726Z-230ad76f/cargo-test.log).
- Source line coverage reached 82.01% for Rust and 86.83% for Python, totaling 84.18% across both suites. [`results/local/verification/20261129T065726Z-230ad76f/rust-coverage.json`](../results/local/verification/20261129T065726Z-230ad76f/rust-coverage.json), [`results/local/verification/20261129T065726Z-230ad76f/python-coverage.json`](../results/local/verification/20261129T065726Z-230ad76f/python-coverage.json), and [`results/local/verification/20261129T065726Z-230ad76f/combined-coverage.json`](../results/local/verification/20261129T065726Z-230ad76f/combined-coverage.json).

## Remaining risks

- The local profiles use cached images and a static kind node. Cloud estimates still need measurements for worker-node provisioning and uncached image pulls.
- The Redis PVC shares the kind node's storage. The pod-restart test verifies recovery with that storage intact.

## BLOCKED items and owner commands

None for W1. Kind remains running with worker replicas at zero. [`results/local/verification/20261129T065726Z-230ad76f/kind-final-state.json`](../results/local/verification/20261129T065726Z-230ad76f/kind-final-state.json).

To open the running Grafana dashboard, forward its service from the repository root and visit `http://127.0.0.1:13000/d/s2z-inference/scale-to-zero-inference`.

```sh
kubectl --kubeconfig "$PWD/.git/kind-local.kubeconfig" --context kind-s2z-local -n monitoring port-forward --address 127.0.0.1 service/s2z-monitoring-grafana 13000:80
```

## Local commits

- `53c8983` T1.19: record Compose inference burst outcomes
- `57fc120` T1.20: use the selected macOS SDK
- `291f933` T1.21: guard job claims against terminal states
- `e38aab1` T2.1: define the local kind cluster
- `f83afab` T2.2: pin the local KEDA chart
- `44369a9` T2.3: define the Redis and inference workloads
- `c49f109` T2.4: configure local simulator and scale to zero
- `6bb1b39` T2.5: verify arm64 images inside kind
- `98c4923` T2.6: wire kind lifecycle into make
- `0d96547` T2.7: capture the kind scaling smoke test
- `b4d81a9` T2.8: support seeded bursts against kind
- `ff77883` T2.9: capture resilience under worker deletion
- `a512db7` T2.10: verify forced scale-down recovery
- `081ea28` T2.11: reconnect worker reads after Redis restarts
- `9d56542` T2.12: verify long-job reclaim and pending protection
- `b763511` T2.13: record the local resilience acceptance results
- `8a219a1` T3.1: install a small monitoring stack on kind
- `5c18fd3` T3.2: verify app scrapes in Prometheus
- `f3246be` T3.3: provision the Grafana inference dashboard
- `27994be` T3.4: profile cold starts from Kubernetes and Redis
- `a5ecaae` T3.5: measure seeded warm and cold bursts
- `bd58dac` T3.6: summarize latency and sampled capacity
- `1234cae` T3.7: verify three independent local cold starts
- `5112c10` T3.8: build local amd64 inference images
- `019aeba` T3.9: verify local workflows and source coverage
- This document and the final progress update are in the handoff commit.
