//! Worker sidecar: consumes jobs from Redis Streams and runs them on a local model backend.

pub mod backend;
pub mod config;
pub mod jobs;
pub mod reclaim;

use anyhow::Context;
use common::{keys, now_ms};
use config::WorkerConfig;
use redis::aio::{ConnectionManager, ConnectionManagerConfig};
use redis::AsyncCommands;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::Arc;
use std::time::{Duration, Instant};
use tokio::sync::Semaphore;
use tokio_util::sync::CancellationToken;

pub const HEARTBEAT_INTERVAL: Duration = Duration::from_secs(5);
const BLOCK_MS: u64 = 5000;
/// Response timeout for normal commands; the redis crate default (500 ms) is too tight under load.
const COMMAND_TIMEOUT: Duration = Duration::from_secs(5);

/// Counters mirrored from metrics so tests and the exit log can read them.
#[derive(Debug, Default)]
pub struct Stats {
    pub done: AtomicU64,
    pub failed: AtomicU64,
    pub reclaimed: AtomicU64,
    pub dlq: AtomicU64,
    pub duplicates: AtomicU64,
}

pub struct Ctx {
    pub cfg: WorkerConfig,
    pub redis: ConnectionManager,
    pub http: reqwest::Client,
    pub sem: Arc<Semaphore>,
    pub stats: Stats,
}

/// Run until `cancel` fires, then drain in-flight jobs (bounded by DRAIN_TIMEOUT).
pub async fn run(cfg: WorkerConfig, cancel: CancellationToken) -> anyhow::Result<Arc<Ctx>> {
    let started = Instant::now();
    let client = redis::Client::open(cfg.redis_url.as_str()).context("redis url")?;
    let mcfg = ConnectionManagerConfig::new().set_response_timeout(Some(COMMAND_TIMEOUT));
    let mut redis = client
        .get_connection_manager_with_config(mcfg)
        .await
        .context("redis connect")?;
    common::redis_ops::ensure_group(&mut redis)
        .await
        .context("ensure group")?;
    let http = backend::build_client(&cfg).context("http client")?;
    let ctx = Arc::new(Ctx {
        sem: Arc::new(Semaphore::new(cfg.concurrency)),
        cfg,
        redis,
        http,
        stats: Stats::default(),
    });
    register(&ctx).await.context("register worker")?;

    if !backend::wait_ready(&ctx.http, &ctx.cfg, &cancel).await {
        return Ok(ctx);
    }
    let ready = started.elapsed().as_secs_f64();
    metrics::gauge!("worker_backend_ready_seconds").set(ready);
    let _: () = ctx
        .redis
        .clone()
        .hset(
            keys::worker(&ctx.cfg.worker_id),
            "backend_ready_at",
            now_ms(),
        )
        .await?;
    tracing::info!(seconds = ready, "backend ready");

    let bg = cancel.child_token();
    let heartbeat = tokio::spawn(heartbeat(ctx.clone(), bg.clone()));
    let reclaimer = tokio::spawn(reclaim::run(ctx.clone(), bg.clone()));
    let blocking = blocking_connection(&client).await?;
    consume(ctx.clone(), blocking, &cancel).await;
    // Stop the reclaimer first so it cannot start new work while we drain.
    bg.cancel();
    let _ = tokio::join!(heartbeat, reclaimer);
    drain(&ctx).await;
    Ok(ctx)
}

/// A dedicated connection for XREADGROUP BLOCK so it never stalls other commands.
async fn blocking_connection(client: &redis::Client) -> anyhow::Result<ConnectionManager> {
    let cfg = ConnectionManagerConfig::new()
        .set_response_timeout(Some(Duration::from_millis(BLOCK_MS + 5000)));
    client
        .get_connection_manager_with_config(cfg)
        .await
        .context("redis blocking connect")
}

async fn register(ctx: &Ctx) -> redis::RedisResult<()> {
    let key = keys::worker(&ctx.cfg.worker_id);
    let now = now_ms();
    redis::pipe()
        .hset(&key, "started_at", now)
        .hset(&key, "last_heartbeat", now)
        .hset(&key, "env", &ctx.cfg.env)
        .expire(&key, keys::WORKER_TTL_SECS as i64)
        .exec_async(&mut ctx.redis.clone())
        .await
}

async fn heartbeat(ctx: Arc<Ctx>, cancel: CancellationToken) {
    let mut tick = tokio::time::interval(HEARTBEAT_INTERVAL);
    loop {
        tokio::select! {
            _ = cancel.cancelled() => return,
            _ = tick.tick() => {}
        }
        let key = keys::worker(&ctx.cfg.worker_id);
        let res = redis::pipe()
            .hset(&key, "last_heartbeat", now_ms())
            .expire(&key, keys::WORKER_TTL_SECS as i64)
            .exec_async(&mut ctx.redis.clone())
            .await;
        if let Err(e) = res {
            tracing::warn!(error = %e, "heartbeat failed");
        }
    }
}

/// Read new entries when capacity exists. Permits are NOT held during the blocking read (that would
/// starve the reclaimer); each entry acquires its permit after the read. Cancellation is checked
/// between reads, so entries already read are always processed (never stranded as pending).
async fn consume(ctx: Arc<Ctx>, mut con: ConnectionManager, cancel: &CancellationToken) {
    while !cancel.is_cancelled() {
        let free = tokio::select! {
            p = ctx.sem.acquire() => match p {
                Ok(p) => {
                    drop(p);
                    ctx.sem.available_permits().max(1)
                }
                Err(_) => return,
            },
            _ = cancel.cancelled() => return,
        };
        let count = free.min(ctx.cfg.prefetch);
        let entries = match read_batch(&ctx, &mut con, count).await {
            Ok(e) => e,
            Err(e) => {
                tracing::warn!(error = %e, "xreadgroup failed; backing off");
                tokio::time::sleep(Duration::from_secs(1)).await;
                continue;
            }
        };
        for (entry_id, job_id) in entries {
            let Ok(permit) = ctx.sem.clone().acquire_owned().await else {
                return;
            };
            let ctx = ctx.clone();
            tokio::spawn(async move {
                jobs::handle_entry(&ctx, &entry_id, &job_id).await;
                drop(permit);
            });
        }
    }
}

async fn read_batch(
    ctx: &Ctx,
    con: &mut ConnectionManager,
    count: usize,
) -> redis::RedisResult<Vec<(String, String)>> {
    let reply: Option<redis::streams::StreamReadReply> = redis::cmd("XREADGROUP")
        .arg("GROUP")
        .arg(keys::GROUP)
        .arg(&ctx.cfg.worker_id)
        .arg("COUNT")
        .arg(count)
        .arg("BLOCK")
        .arg(BLOCK_MS)
        .arg("STREAMS")
        .arg(keys::STREAM)
        .arg(">")
        .query_async(con)
        .await?;
    let mut out = Vec::new();
    for entry in reply.into_iter().flat_map(|r| r.keys).flat_map(|k| k.ids) {
        match entry.get::<String>("job_id") {
            Some(job_id) => out.push((entry.id, job_id)),
            None => jobs::ack(ctx, &entry.id).await,
        }
    }
    Ok(out)
}

/// Wait for all in-flight jobs to release their permits, up to DRAIN_TIMEOUT.
async fn drain(ctx: &Ctx) {
    tracing::info!("draining in-flight jobs");
    let all = ctx.cfg.concurrency as u32;
    match tokio::time::timeout(ctx.cfg.drain_timeout, ctx.sem.acquire_many(all)).await {
        Ok(_) => tracing::info!("drained"),
        Err(_) => tracing::warn!("drain timeout; unfinished jobs stay pending for reclaim"),
    }
}

impl Stats {
    pub fn snapshot(&self) -> [u64; 5] {
        [
            &self.done,
            &self.failed,
            &self.reclaimed,
            &self.dlq,
            &self.duplicates,
        ]
        .map(|a| a.load(Ordering::Relaxed))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[tokio::test]
    async fn blocking_connection_recovers_after_disconnect() {
        let Some(mut control) = common::test_redis::test_redis().await else {
            return;
        };
        let client = redis::Client::open(control.url.as_str()).unwrap();
        let mut blocking = blocking_connection(&client).await.unwrap();
        let original: u64 = redis::cmd("CLIENT")
            .arg("ID")
            .query_async(&mut blocking)
            .await
            .unwrap();
        let killed: u64 = redis::cmd("CLIENT")
            .arg("KILL")
            .arg("ID")
            .arg(original)
            .query_async(&mut control)
            .await
            .unwrap();
        assert_eq!(killed, 1);
        let recovered = tokio::time::timeout(Duration::from_secs(4), async {
            for _ in 0..20 {
                let id: redis::RedisResult<u64> = redis::cmd("CLIENT")
                    .arg("ID")
                    .query_async(&mut blocking)
                    .await;
                if let Ok(id) = id {
                    return Some(id);
                }
                tokio::time::sleep(Duration::from_millis(100)).await;
            }
            None
        })
        .await
        .unwrap();
        assert!(recovered.is_some_and(|id| id != original));
    }
}
