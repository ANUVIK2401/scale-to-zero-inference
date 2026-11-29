//! Processing one stream entry: run the job against the backend, complete idempotently, ack.

use crate::backend::{stream_chat, BackendError};
use crate::Ctx;
use common::redis_ops::{complete_job, set_terminal, Completion, CompletionOutcome};
use common::{keys, now_ms, JobPayload, JobStatus};
use redis::AsyncCommands;
use std::collections::HashMap;
use std::sync::atomic::Ordering;
use std::time::Instant;

/// What to do with the stream entry after an attempt.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Disposition {
    Ack,
    /// Leave pending so the reclaimer retries it after VISIBILITY_TIMEOUT.
    Retry,
}

pub async fn ack(ctx: &Ctx, entry_id: &str) {
    let mut con = ctx.redis.clone();
    let res: redis::RedisResult<u64> = con.xack(keys::STREAM, keys::GROUP, &[entry_id]).await;
    if let Err(e) = res {
        tracing::warn!(entry_id, error = %e, "xack failed; entry will be reclaimed");
    }
}

/// Process one entry end to end and ack when appropriate. Redis errors leave it pending.
pub async fn handle_entry(ctx: &Ctx, entry_id: &str, job_id: &str) {
    match process(ctx, job_id).await {
        Ok(Disposition::Ack) => ack(ctx, entry_id).await,
        Ok(Disposition::Retry) => {}
        Err(e) => tracing::warn!(job_id, error = %e, "redis error while processing; left pending"),
    }
}

async fn process(ctx: &Ctx, job_id: &str) -> redis::RedisResult<Disposition> {
    let mut con = ctx.redis.clone();
    let key = keys::job(job_id);
    let h: HashMap<String, String> = con.hgetall(&key).await?;
    let status = h.get("status").and_then(|s| s.parse::<JobStatus>().ok());
    let Some(status) = status else {
        tracing::warn!(job_id, "job hash missing or invalid; acking");
        return Ok(Disposition::Ack);
    };
    if status.is_terminal() {
        return Ok(Disposition::Ack);
    }
    let payload: JobPayload = match h.get("payload").map(|p| serde_json::from_str(p)) {
        Some(Ok(p)) => p,
        _ => {
            set_terminal(
                &mut con,
                job_id,
                JobStatus::Failed,
                "invalid payload",
                now_ms(),
            )
            .await?;
            record(ctx, "failed");
            return Ok(Disposition::Ack);
        }
    };
    redis::pipe()
        .hset_multiple(
            &key,
            &[
                ("status", "running"),
                ("worker", ctx.cfg.worker_id.as_str()),
            ],
        )
        .hset(&key, "claimed_at", now_ms())
        .hincr(&key, "attempts", 1)
        .exec_async(&mut con)
        .await?;
    run_backend(ctx, &mut con, job_id, &payload).await
}

async fn run_backend(
    ctx: &Ctx,
    con: &mut redis::aio::ConnectionManager,
    job_id: &str,
    payload: &JobPayload,
) -> redis::RedisResult<Disposition> {
    let start = Instant::now();
    let claimed_ms = now_ms();
    match stream_chat(&ctx.http, &ctx.cfg, payload).await {
        Ok(r) => {
            let finished_at = now_ms();
            let first = r.first_token_at.unwrap_or(finished_at);
            let c = Completion {
                output: r.output,
                prompt_tokens: r.prompt_tokens,
                completion_tokens: r.completion_tokens,
                first_token_at: first,
                finished_at,
                worker: ctx.cfg.worker_id.clone(),
            };
            let outcome = complete_job(con, job_id, &c).await?;
            metrics::histogram!("worker_job_seconds").record(start.elapsed().as_secs_f64());
            if let Some(t) = r.first_token_at {
                metrics::histogram!("worker_ttft_seconds")
                    .record(t.saturating_sub(claimed_ms) as f64 / 1000.0);
            }
            on_outcome(ctx, job_id, outcome);
            Ok(Disposition::Ack)
        }
        Err(BackendError::Client(code, msg)) => {
            set_terminal(
                con,
                job_id,
                JobStatus::Failed,
                &format!("backend {code}: {msg}"),
                now_ms(),
            )
            .await?;
            record(ctx, "failed");
            Ok(Disposition::Ack)
        }
        Err(BackendError::Retryable(msg)) => {
            tracing::warn!(job_id, error = %msg, "retryable backend error; left pending");
            let _: () = con.hset(keys::job(job_id), "error", &msg).await?;
            Ok(Disposition::Retry)
        }
    }
}

fn on_outcome(ctx: &Ctx, job_id: &str, outcome: CompletionOutcome) {
    match outcome {
        CompletionOutcome::Won => record(ctx, "done"),
        CompletionOutcome::Lost => {
            ctx.stats.duplicates.fetch_add(1, Ordering::Relaxed);
            metrics::counter!("duplicate_completions_total").increment(1);
            tracing::info!(
                job_id,
                "duplicate completion (another attempt already finished)"
            );
        }
        CompletionOutcome::Missing => tracing::warn!(job_id, "job hash expired before completion"),
    }
}

pub fn record(ctx: &Ctx, status: &'static str) {
    let counter = match status {
        "done" => &ctx.stats.done,
        _ => &ctx.stats.failed,
    };
    counter.fetch_add(1, Ordering::Relaxed);
    metrics::counter!("worker_jobs_completed_total", "status" => status).increment(1);
}
