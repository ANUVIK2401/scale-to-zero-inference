# Burst latency and worker capacity

| Phase | Jobs | Done | Latency samples | Latency p50 (ms) | Latency p95 (ms) | TTFT samples | TTFT p50 (ms) | TTFT p95 (ms) |
|---|---|---|---|---|---|---|---|---|
| warm | 10 | 10 | 10 | 1348 | 2292.05 | 10 | 1306.5 | 2238.5 |
| cold | 10 | 10 | 10 | 5747 | 6628.35 | 10 | 5675 | 6600.45 |

Ready workers used 30.115 replica-seconds.
The worker pool used 0 node-seconds.

Latencies use Redis job timestamps. The capacity totals hold each sampled count until the next timestamp and cover the recorded observation interval.

Source files are `jobs.csv` and `metrics.csv` in this run.
