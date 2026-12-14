//! HTTP handlers for ARCHITECTURE section 2.4.

use crate::error::ApiError;
use crate::store;
use crate::AppState;
use axum::extract::{Path, Query, State};
use axum::http::{header, HeaderMap, StatusCode};
use axum::response::{IntoResponse, Response};
use axum::Json;
use common::{keys, now_ms, Job, JobPayload, Message};
use redis::AsyncCommands;
use serde::Deserialize;
use serde_json::json;
use std::time::Duration;
use tokio::time::Instant;

pub const LONG_POLL_CAP_SECS: u64 = 30;
const POLL_INTERVAL: Duration = Duration::from_millis(200);
const MAX_IDEMPOTENCY_KEY_LEN: usize = 128;
const RETRY_AFTER_SECS: u64 = 5;

/// Submit with idempotency and admission control. Returns the job id.
pub async fn submit(
    state: &AppState,
    headers: &HeaderMap,
    payload: JobPayload,
) -> Result<String, ApiError> {
    payload
        .validate()
        .map_err(|e| ApiError::BadRequest(e.to_string()))?;
    let mut con = state.redis.clone();
    let idem = idempotency_key(headers)?;
    if let Some(k) = &idem {
        if let Some(existing) = con.get::<_, Option<String>>(keys::idem(k)).await? {
            return Ok(existing);
        }
    }
    if store::queue_depth(&mut con).await?.total() > state.cfg.max_queue {
        metrics::counter!("gateway_jobs_rejected_total").increment(1);
        return Err(ApiError::QueueFull {
            retry_after_secs: RETRY_AFTER_SECS,
        });
    }
    let job_id = uuid::Uuid::now_v7().to_string();
    if let Some(k) = &idem {
        let opts = redis::SetOptions::default()
            .conditional_set(redis::ExistenceCheck::NX)
            .with_expiration(redis::SetExpiry::EX(keys::IDEM_TTL_SECS));
        let won: Option<String> = con.set_options(keys::idem(k), &job_id, opts).await?;
        if won.is_none() {
            // Lost a race with a concurrent request using the same key.
            let existing: Option<String> = con.get(keys::idem(k)).await?;
            return existing
                .ok_or_else(|| ApiError::BadRequest("idempotency key race, retry".into()));
        }
    }
    store::create_job(
        &mut con,
        &job_id,
        &payload,
        now_ms(),
        state.cfg.stream_maxlen,
    )
    .await?;
    metrics::counter!("gateway_jobs_submitted_total").increment(1);
    Ok(job_id)
}

fn idempotency_key(headers: &HeaderMap) -> Result<Option<String>, ApiError> {
    let Some(v) = headers.get("idempotency-key") else {
        return Ok(None);
    };
    let s = v
        .to_str()
        .map_err(|_| ApiError::BadRequest("Idempotency-Key must be ASCII".into()))?;
    if s.is_empty() || s.len() > MAX_IDEMPOTENCY_KEY_LEN || !s.chars().all(|c| c.is_ascii_graphic())
    {
        return Err(ApiError::BadRequest(format!(
            "Idempotency-Key must be 1..={MAX_IDEMPOTENCY_KEY_LEN} visible ASCII characters"
        )));
    }
    Ok(Some(s.to_string()))
}

fn accepted(job_id: &str, prefix: &str) -> Response {
    let url = format!("{prefix}/{job_id}");
    (
        StatusCode::ACCEPTED,
        [(header::LOCATION, url.clone())],
        Json(json!({ "job_id": job_id, "status_url": url })),
    )
        .into_response()
}

pub async fn post_job(
    State(state): State<AppState>,
    headers: HeaderMap,
    Json(payload): Json<JobPayload>,
) -> Result<Response, ApiError> {
    let job_id = submit(&state, &headers, payload).await?;
    Ok(accepted(&job_id, "/v1/jobs"))
}

#[derive(Debug, Deserialize)]
pub struct WaitQuery {
    pub wait: Option<u64>,
}

/// Poll the job hash every 200 ms until it is terminal or `timeout` elapses.
pub async fn wait_for_job(
    state: &AppState,
    job_id: &str,
    timeout: Duration,
) -> Result<Option<Job>, ApiError> {
    let mut con = state.redis.clone();
    let deadline = Instant::now() + timeout;
    loop {
        let job = store::load_job(&mut con, job_id).await?;
        let terminal = job.as_ref().is_none_or(|j| j.status.is_terminal());
        if terminal || Instant::now() + POLL_INTERVAL > deadline {
            return Ok(job);
        }
        tokio::time::sleep(POLL_INTERVAL).await;
    }
}

pub async fn get_job(
    State(state): State<AppState>,
    Path(job_id): Path<String>,
    Query(q): Query<WaitQuery>,
) -> Result<Json<Job>, ApiError> {
    let wait = Duration::from_secs(q.wait.unwrap_or(0).min(LONG_POLL_CAP_SECS));
    wait_for_job(&state, &job_id, wait)
        .await?
        .map(Json)
        .ok_or(ApiError::NotFound)
}

#[derive(Debug, Deserialize)]
pub struct ChatRequest {
    pub messages: Vec<Message>,
    pub model: Option<String>,
    pub max_tokens: Option<u32>,
    pub temperature: Option<f32>,
    #[serde(default)]
    pub stream: bool,
}

pub async fn chat_completions<const HYBRID: bool>(
    State(state): State<AppState>,
    headers: HeaderMap,
    Json(req): Json<ChatRequest>,
) -> Result<Response, ApiError> {
    if req.stream {
        return Err(ApiError::BadRequest(
            "stream=true is not supported; use /v1/jobs".into(),
        ));
    }
    let payload = JobPayload {
        messages: req.messages,
        max_tokens: req.max_tokens.unwrap_or(128),
        temperature: req.temperature.unwrap_or(0.0),
        model: req.model.clone(),
    };
    let job_id = submit(&state, &headers, payload).await?;
    let Some(job) = wait_for_job(&state, &job_id, state.cfg.sync_timeout).await? else {
        return Err(ApiError::NotFound);
    };
    match job.status {
        common::JobStatus::Done => {
            let (p, c) = store::load_usage(&mut state.redis.clone(), &job_id).await?;
            Ok(Json(openai_body(
                &job,
                req.model.as_deref().unwrap_or("default"),
                p,
                c,
            ))
            .into_response())
        }
        common::JobStatus::Failed | common::JobStatus::Dead => Err(ApiError::JobFailed {
            status: job.status.to_string(),
            detail: job.error.unwrap_or_default(),
        }),
        _ => Ok(accepted(
            &job_id,
            if HYBRID { "/v1/chat/jobs" } else { "/v1/jobs" },
        )),
    }
}

fn openai_body(
    job: &Job,
    model: &str,
    prompt_tokens: u64,
    completion_tokens: u64,
) -> serde_json::Value {
    json!({
        "id": format!("chatcmpl-{}", job.job_id),
        "object": "chat.completion",
        "created": job.timings.finished_at.unwrap_or_else(now_ms) / 1000,
        "model": model,
        "choices": [{
            "index": 0,
            "message": { "role": "assistant", "content": job.output.clone().unwrap_or_default() },
            "finish_reason": "stop"
        }],
        "usage": {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": prompt_tokens + completion_tokens
        }
    })
}
