# Burst latency and worker capacity

| Phase | Jobs | Done | Latency samples | Latency p50 (ms) | Latency p95 (ms) | TTFT samples | TTFT p50 (ms) | TTFT p95 (ms) |
|---|---|---|---|---|---|---|---|---|
| warm | 50 | 50 | 50 | 43109 | 79345 | 50 | 41806 | 78051.4 |
| cold | 50 | 50 | 50 | 243630 | 272654 | 50 | 242158 | 271144 |

Ready workers used 642.787 replica-seconds.
The worker pool used 1266.12 node-seconds.

Latencies use Redis job timestamps. The capacity totals hold each sampled count until the next timestamp and cover the recorded observation interval.

Source files are `jobs.csv` and `metrics.csv` in this run.
