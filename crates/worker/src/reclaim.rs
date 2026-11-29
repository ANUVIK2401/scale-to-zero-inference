//! Reclaimer: XAUTOCLAIM entries idle longer than VISIBILITY_TIMEOUT; retry or dead-letter them.

use crate::jobs::{ack, handle_entry};
use crate::Ctx;
use common::redis_ops::set_terminal;
use common::{keys, now_ms, JobStatus};
use redis::AsyncCommands;
use std::sync::atomic::Ordering;
use std::sync::Arc;
use tokio_util::sync::CancellationToken;

const CLAIM_COUNT: usize = 50;

pub async fn run(ctx: Arc<Ctx>, cancel: CancellationToken) {
    let mut tick = tokio::time::interval(ctx.cfg.reclaim_interval);
    loop {
        tokio::select! {
            _ = cancel.cancelled() => return,
            _ = tick.tick() => {}
        }
        if let Err(e) = sweep(&ctx, &cancel).await {
            tracing::warn!(error = %e, "reclaim sweep failed");
        }
    }
}

/// Claim at most as many idle entries as there are free permits, so a claimed entry starts
/// immediately and its idle clock is not reset while it waits.
async fn sweep(ctx: &Arc<Ctx>, cancel: &CancellationToken) -> redis::RedisResult<()> {
    let free = ctx.sem.available_permits().min(CLAIM_COUNT);
    if free == 0 {
        return Ok(());
    }
    let mut con = ctx.redis.clone();
    let reply: redis::streams::StreamAutoClaimReply = redis::cmd("XAUTOCLAIM")
        .arg(keys::STREAM)
        .arg(keys::GROUP)
        .arg(&ctx.cfg.worker_id)
        .arg(ctx.cfg.visibility_timeout.as_millis() as u64)
        .arg("0-0")
        .arg("COUNT")
        .arg(free)
        .query_async(&mut con)
        .await?;
    for id in &reply.deleted_ids {
        ack(ctx, id).await;
    }
    for entry in reply.claimed {
        if cancel.is_cancelled() {
            return Ok(());
        }
        let Some(job_id) = entry.get::<String>("job_id") else {
            ack(ctx, &entry.id).await;
            continue;
        };
        reclaim_one(ctx, &mut con, entry.id, job_id, cancel).await?;
    }
    Ok(())
}

async fn reclaim_one(
    ctx: &Arc<Ctx>,
    con: &mut redis::aio::ConnectionManager,
    entry_id: String,
    job_id: String,
    cancel: &CancellationToken,
) -> redis::RedisResult<()> {
    let attempts: Option<u32> = con.hget(keys::job(&job_id), "attempts").await?;
    let attempts = attempts.unwrap_or(0);
    if attempts >= ctx.cfg.max_attempts {
        let reason = format!("exceeded MAX_ATTEMPTS={}", ctx.cfg.max_attempts);
        let _: String = redis::cmd("XADD")
            .arg(keys::DLQ_STREAM)
            .arg("*")
            .arg(&[("job_id", job_id.as_str()), ("reason", reason.as_str())])
            .arg("attempts")
            .arg(attempts)
            .query_async(con)
            .await?;
        set_terminal(con, &job_id, JobStatus::Dead, &reason, now_ms()).await?;
        ack(ctx, &entry_id).await;
        ctx.stats.dlq.fetch_add(1, Ordering::Relaxed);
        metrics::counter!("worker_dlq_total").increment(1);
        tracing::warn!(job_id, attempts, "dead-lettered");
        return Ok(());
    }
    ctx.stats.reclaimed.fetch_add(1, Ordering::Relaxed);
    metrics::counter!("worker_reclaimed_total").increment(1);
    // If cancelled while waiting, the entry stays pending (now owned by us) for the next reclaim.
    let permit = tokio::select! {
        p = ctx.sem.clone().acquire_owned() => match p {
            Ok(p) => p,
            Err(_) => return Ok(()),
        },
        _ = cancel.cancelled() => return Ok(()),
    };
    let ctx = ctx.clone();
    tokio::spawn(async move {
        handle_entry(&ctx, &entry_id, &job_id).await;
        drop(permit);
    });
    Ok(())
}
