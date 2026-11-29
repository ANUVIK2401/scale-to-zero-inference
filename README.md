# scale-to-zero-inference

Async LLM inference that costs nothing when idle. A Rust gateway queues jobs in Redis Streams, KEDA scales model workers from 0 to N, no job is lost, and every second of cold start is measured.

Status: under construction. The plan is [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md); progress is in [PROGRESS.md](PROGRESS.md). No results yet.

## Development

Requirements: Rust (stable), [uv](https://docs.astral.sh/uv/), Docker.

```bash
docker run -d --name s2z-redis -p 6379:6379 redis:7   # Redis for tests and local runs
export REDIS_URL=redis://127.0.0.1:6379
make test                                              # fmt, clippy -D warnings, cargo test, pytest
cargo run -p gateway                                   # listens on 0.0.0.0:8080
```

Gateway configuration (env): `REDIS_URL`, `LISTEN_ADDR` (default `0.0.0.0:8080`), `MAX_QUEUE` (1000), `SYNC_TIMEOUT` seconds (30), `STREAM_MAXLEN` (100000).

### API examples

Submit a job (202 with `job_id`; 429 with `Retry-After` when the backlog exceeds `MAX_QUEUE`):

```bash
curl -s -X POST localhost:8080/v1/jobs \
  -H 'content-type: application/json' \
  -H 'Idempotency-Key: demo-1' \
  -d '{"messages":[{"role":"user","content":"Say hi"}],"max_tokens":32}'
```

Read it, or long-poll up to 30 s until it finishes:

```bash
curl -s localhost:8080/v1/jobs/<job_id>
curl -s 'localhost:8080/v1/jobs/<job_id>?wait=30'
```

OpenAI-compatible call (waits up to `SYNC_TIMEOUT`, else 202 with a `Location` header):

```bash
curl -s -X POST localhost:8080/v1/chat/completions \
  -H 'content-type: application/json' \
  -d '{"model":"qwen2.5:0.5b","messages":[{"role":"user","content":"Say hi"}]}'
```

Metrics and health:

```bash
curl -s localhost:8080/metrics
curl -s localhost:8080/healthz
```

## License

MIT
