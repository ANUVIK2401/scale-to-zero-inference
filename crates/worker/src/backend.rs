//! Client for an OpenAI-compatible model backend (Ollama, vLLM, sim).
//! Streaming format verified against Ollama 0.17.7 on 2026-11-28: SSE `data: {chunk}` lines,
//! `choices[0].delta.content`, a final usage chunk when `stream_options.include_usage` is set,
//! then `data: [DONE]`. Unknown model returns 404.

use crate::config::{BackendKind, WorkerConfig};
use common::{now_ms, JobPayload};
use futures_util::StreamExt;
use serde_json::{json, Value};
use std::time::Duration;
use tokio_util::sync::CancellationToken;

const HEALTH_POLL: Duration = Duration::from_millis(500);
/// Initial delay while a scale-from-zero backend is at capacity.
const SCALE_UP_RETRY: Duration = Duration::from_secs(1);

#[derive(Debug, thiserror::Error, PartialEq, Eq)]
pub enum BackendError {
    /// 4xx or a malformed request: retrying will not help.
    #[error("backend rejected request ({0}): {1}")]
    Client(u16, String),
    /// 5xx, timeouts, connection errors, truncated streams: leave unacked for reclaim.
    #[error("backend unavailable: {0}")]
    Retryable(String),
}

#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct ChatResult {
    pub output: String,
    pub prompt_tokens: u64,
    pub completion_tokens: u64,
    pub first_token_at: Option<u64>,
}

/// Incremental SSE parser: feed bytes, get complete `data:` payloads.
#[derive(Debug, Default)]
pub struct SseParser {
    buf: Vec<u8>,
}

impl SseParser {
    pub fn feed(&mut self, bytes: &[u8]) -> Vec<String> {
        self.buf.extend_from_slice(bytes);
        let mut out = Vec::new();
        while let Some(pos) = self.buf.iter().position(|b| *b == b'\n') {
            let line: Vec<u8> = self.buf.drain(..=pos).collect();
            let line = String::from_utf8_lossy(&line);
            if let Some(data) = line.trim_end().strip_prefix("data:") {
                out.push(data.trim_start().to_string());
            }
        }
        out
    }
}

/// Apply one SSE data payload. Returns true on `[DONE]`.
pub fn apply_event(data: &str, acc: &mut ChatResult) -> Result<bool, BackendError> {
    if data == "[DONE]" {
        return Ok(true);
    }
    let v: Value = serde_json::from_str(data)
        .map_err(|e| BackendError::Retryable(format!("bad stream chunk: {e}")))?;
    if let Some(text) = v
        .pointer("/choices/0/delta/content")
        .and_then(Value::as_str)
    {
        if !text.is_empty() {
            acc.first_token_at.get_or_insert_with(now_ms);
            acc.output.push_str(text);
        }
    }
    if let Some(u) = v.get("usage").filter(|u| u.is_object()) {
        acc.prompt_tokens = u["prompt_tokens"].as_u64().unwrap_or(acc.prompt_tokens);
        acc.completion_tokens = u["completion_tokens"]
            .as_u64()
            .unwrap_or(acc.completion_tokens);
    }
    Ok(false)
}

pub fn build_client(cfg: &WorkerConfig) -> reqwest::Result<reqwest::Client> {
    reqwest::Client::builder()
        .timeout(cfg.request_timeout)
        .connect_timeout(Duration::from_secs(5))
        // Never reuse an idle connection: after the backend scales to zero, a reused connection
        // was observed to hang until request_timeout (Docker Desktop NAT to Cloud Run).
        .pool_max_idle_per_host(0)
        .tcp_keepalive(Duration::from_secs(30))
        .build()
}

/// Attach `Authorization: Bearer` when BACKEND_BEARER_TOKEN(_FILE) is set.
async fn with_auth(
    req: reqwest::RequestBuilder,
    cfg: &WorkerConfig,
) -> Result<reqwest::RequestBuilder, BackendError> {
    match &cfg.backend_auth {
        None => Ok(req),
        Some(a) => a
            .token()
            .await
            .map(|t| req.bearer_auth(t))
            .map_err(|e| BackendError::Retryable(format!("bearer token: {e}"))),
    }
}

/// Stream one chat completion and collect the output.
pub async fn stream_chat(
    http: &reqwest::Client,
    cfg: &WorkerConfig,
    payload: &JobPayload,
) -> Result<ChatResult, BackendError> {
    let deadline = std::time::Instant::now() + cfg.request_timeout;
    tokio::time::timeout_at(deadline.into(), stream_until(http, cfg, payload, deadline))
        .await
        .map_err(|_| BackendError::Retryable("request timeout".into()))?
}

async fn stream_until(
    http: &reqwest::Client,
    cfg: &WorkerConfig,
    payload: &JobPayload,
    deadline: std::time::Instant,
) -> Result<ChatResult, BackendError> {
    let body = json!({
        "model": cfg.model,
        "messages": payload.messages,
        "max_tokens": payload.max_tokens,
        "temperature": payload.temperature,
        "stream": true,
        "stream_options": { "include_usage": true },
    });
    let url = format!(
        "{}/v1/chat/completions",
        cfg.backend_url.trim_end_matches('/')
    );
    // During a cold GPU start Cloud Run can abort a queued request with HTTP 500.
    // Only retry before the stream has started. Bound all sends by the same deadline.
    let mut retries = 0_u32;
    let resp = loop {
        // Authentication and every send share the deadline across 429 retries.
        let send = async {
            with_auth(http.post(&url).json(&body), cfg)
                .await?
                .send()
                .await
                .map_err(|e| BackendError::Retryable(e.to_string()))
        };
        let resp = tokio::time::timeout_at(tokio::time::Instant::from_std(deadline), send)
            .await
            .map_err(|_| BackendError::Retryable("request timeout".into()))??;
        let status = resp.status().as_u16();
        let transient =
            status == 429 || (cfg.env == "cloudrun" && matches!(status, 500 | 502 | 503 | 504));
        let delay = SCALE_UP_RETRY * (1 << retries.saturating_sub(1).min(3));
        if !transient || std::time::Instant::now() + delay >= deadline {
            break resp;
        }
        drop(resp);
        retries += 1;
        metrics::counter!("worker_backend_retries_total", "status" => status.to_string())
            .increment(1);
        tracing::info!(status, retries, "retrying transient backend response");
        tokio::time::sleep(delay).await;
    };
    let status = resp.status();
    if status.is_client_error() && status != reqwest::StatusCode::TOO_MANY_REQUESTS {
        let text = resp.text().await.unwrap_or_default();
        return Err(BackendError::Client(
            status.as_u16(),
            text.chars().take(500).collect(),
        ));
    }
    if !status.is_success() {
        return Err(BackendError::Retryable(format!("status {status}")));
    }
    let mut parser = SseParser::default();
    let mut acc = ChatResult::default();
    let mut stream = resp.bytes_stream();
    // A stream that stops sending (backend instance replaced, NAT drop) must fail fast so the job
    // stays unacked and the reclaimer retries it; reqwest's own timeout only bounds the total.
    loop {
        let next = tokio::time::timeout(cfg.idle_timeout, stream.next())
            .await
            .map_err(|_| {
                BackendError::Retryable(format!("stream idle for {:?}", cfg.idle_timeout))
            })?;
        let Some(chunk) = next else { break };
        let chunk = chunk.map_err(|e| BackendError::Retryable(e.to_string()))?;
        for data in parser.feed(&chunk) {
            if apply_event(&data, &mut acc)? {
                return Ok(acc);
            }
        }
    }
    Err(BackendError::Retryable("stream ended before [DONE]".into()))
}

async fn is_ready(http: &reqwest::Client, cfg: &WorkerConfig) -> bool {
    let base = cfg.backend_url.trim_end_matches('/');
    let health = format!("{base}{}", cfg.backend_health_path);
    let Ok(req) = with_auth(http.get(health), cfg).await else {
        return false;
    };
    let healthy = matches!(req.send().await, Ok(r) if r.status().is_success());
    if !healthy || cfg.backend_kind != BackendKind::Ollama {
        return healthy;
    }
    // Ollama answers `/` before the model is pulled; require it in `/api/tags`.
    let Ok(resp) = http.get(format!("{base}/api/tags")).send().await else {
        return false;
    };
    let Ok(tags) = resp.json::<Value>().await else {
        return false;
    };
    tags["models"].as_array().is_some_and(|ms| {
        ms.iter()
            .any(|m| m["name"].as_str() == Some(cfg.model.as_str()))
    })
}

/// Poll until the backend is healthy (and, for Ollama, has the model). False if cancelled first.
pub async fn wait_ready(
    http: &reqwest::Client,
    cfg: &WorkerConfig,
    cancel: &CancellationToken,
) -> bool {
    loop {
        if is_ready(http, cfg).await {
            return true;
        }
        tokio::select! {
            _ = cancel.cancelled() => return false,
            _ = tokio::time::sleep(HEALTH_POLL) => {}
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parser_handles_split_chunks_and_done() {
        let mut p = SseParser::default();
        let mut acc = ChatResult::default();
        let a = br#"data: {"choices":[{"delta":{"content":"Hel"}}]}"#;
        let (left, right) = a.split_at(10);
        assert!(p.feed(left).is_empty(), "no complete line yet");
        let mut events = p.feed(right);
        events.extend(p.feed(b"\n\ndata: {\"choices\":[{\"delta\":{\"content\":\"lo\"}}]}\n\n"));
        events.extend(p.feed(b"data: {\"choices\":[],\"usage\":{\"prompt_tokens\":31,\"completion_tokens\":5}}\n\ndata: [DONE]\n\n"));
        let mut done = false;
        for e in &events {
            done = apply_event(e, &mut acc).unwrap();
        }
        assert!(done);
        assert_eq!(acc.output, "Hello");
        assert_eq!((acc.prompt_tokens, acc.completion_tokens), (31, 5));
        assert!(acc.first_token_at.is_some());
    }

    #[tokio::test]
    async fn with_auth_sets_bearer_header() {
        let mut cfg = WorkerConfig::from_lookup(&|_| None).unwrap();
        let http = reqwest::Client::new();
        let req = with_auth(http.get("http://x/health"), &cfg)
            .await
            .unwrap()
            .build()
            .unwrap();
        assert!(req.headers().get("authorization").is_none());
        cfg.backend_auth = Some(crate::config::BackendAuth::Token("tok".into()));
        let req = with_auth(http.get("http://x/health"), &cfg)
            .await
            .unwrap()
            .build()
            .unwrap();
        assert_eq!(req.headers()["authorization"], "Bearer tok");
        cfg.backend_auth = Some(crate::config::BackendAuth::File("/nonexistent/s2z".into()));
        assert!(matches!(
            with_auth(http.get("http://x/health"), &cfg).await,
            Err(BackendError::Retryable(_))
        ));
    }

    #[test]
    fn empty_delta_does_not_set_first_token() {
        let mut acc = ChatResult::default();
        apply_event(
            r#"{"choices":[{"delta":{"role":"assistant","content":""}}]}"#,
            &mut acc,
        )
        .unwrap();
        assert!(acc.first_token_at.is_none());
        assert!(matches!(
            apply_event("not json", &mut acc),
            Err(BackendError::Retryable(_))
        ));
    }
}
