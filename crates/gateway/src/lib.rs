//! Gateway service: accepts jobs over HTTP and queues them in Redis Streams.

pub mod api;
pub mod error;
pub mod store;

use axum::extract::{MatchedPath, Request, State};
use axum::middleware::{self, Next};
use axum::response::{IntoResponse, Response};
use axum::routing::{get, post};
use axum::Router;
use common::GatewayConfig;
use metrics_exporter_prometheus::{Matcher, PrometheusBuilder, PrometheusHandle};
use redis::aio::ConnectionManager;
use std::sync::OnceLock;
use std::time::{Duration, Instant};

pub const QUEUE_POLL_INTERVAL: Duration = Duration::from_secs(2);
const LATENCY_BUCKETS: &[f64] = &[
    0.001, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0,
];

#[derive(Clone)]
pub struct AppState {
    pub redis: ConnectionManager,
    pub cfg: GatewayConfig,
    pub metrics: PrometheusHandle,
}

/// Install the Prometheus recorder once per process and return its handle.
pub fn metrics_handle() -> PrometheusHandle {
    static HANDLE: OnceLock<PrometheusHandle> = OnceLock::new();
    HANDLE
        .get_or_init(|| {
            let builder = PrometheusBuilder::new()
                .set_buckets_for_metric(Matcher::Suffix("_seconds".into()), LATENCY_BUCKETS)
                .unwrap_or_else(|_| PrometheusBuilder::new());
            match builder.install_recorder() {
                Ok(h) => h,
                Err(e) => {
                    tracing::error!(error = %e, "metrics recorder install failed; using a detached recorder");
                    PrometheusBuilder::new().build_recorder().handle()
                }
            }
        })
        .clone()
}

pub fn router(state: AppState) -> Router {
    base(state.clone())
        .route(
            "/v1/chat/completions",
            post(api::chat_completions::<false>).with_state(state),
        )
        .layer(middleware::from_fn(track_latency))
}

/// Each pool owns its stream, admission limit, idempotency keys and status URLs.
pub fn hybrid_router(batch: AppState, chat: AppState) -> Router {
    let live = Router::new()
        .route("/v1/chat/completions", post(api::chat_completions::<true>))
        .route("/v1/chat/jobs/{id}", get(api::get_job))
        .with_state(chat);
    base(batch)
        .merge(live)
        .layer(middleware::from_fn(track_latency))
}

fn base(state: AppState) -> Router {
    Router::new()
        .route("/v1/jobs", post(api::post_job))
        .route("/v1/jobs/{id}", get(api::get_job))
        .route("/metrics", get(render_metrics))
        .route("/healthz", get(|| async { "ok" }))
        .with_state(state)
}

async fn render_metrics(State(state): State<AppState>) -> impl IntoResponse {
    state.metrics.render()
}

async fn track_latency(req: Request, next: Next) -> Response {
    let path = req
        .extensions()
        .get::<MatchedPath>()
        .map(|p| p.as_str().to_string())
        .unwrap_or_else(|| "unmatched".into());
    let method = req.method().to_string();
    let start = Instant::now();
    let resp = next.run(req).await;
    let status = resp.status().as_u16().to_string();
    metrics::histogram!("gateway_http_request_seconds", "path" => path, "method" => method, "status" => status)
        .record(start.elapsed().as_secs_f64());
    resp
}

/// Publish `queue_lag` and `queue_pending` every `QUEUE_POLL_INTERVAL` until cancelled.
pub async fn poll_queue(con: ConnectionManager, cancel: tokio_util::sync::CancellationToken) {
    poll_depth(con, cancel, "queue_lag", "queue_pending").await;
}

pub async fn poll_chat(con: ConnectionManager, cancel: tokio_util::sync::CancellationToken) {
    poll_depth(con, cancel, "chat_queue_lag", "chat_queue_pending").await;
}

async fn poll_depth(
    mut con: ConnectionManager,
    cancel: tokio_util::sync::CancellationToken,
    lag: &'static str,
    pending: &'static str,
) {
    let mut tick = tokio::time::interval(QUEUE_POLL_INTERVAL);
    loop {
        tokio::select! {
            _ = cancel.cancelled() => return,
            _ = tick.tick() => {}
        }
        match store::queue_depth(&mut con).await {
            Ok(d) => {
                metrics::gauge!(lag).set(d.lag as f64);
                metrics::gauge!(pending).set(d.pending as f64);
            }
            Err(e) => tracing::warn!(error = %e, "queue depth poll failed"),
        }
    }
}

/// Use a short-lived marker so DNS aliases cannot silently collapse the pools.
pub async fn ensure_isolated(
    batch: &mut ConnectionManager,
    chat: &mut ConnectionManager,
) -> anyhow::Result<()> {
    use redis::AsyncCommands;
    let key = format!("s2z:isolation:{}", uuid::Uuid::now_v7());
    let _: () = batch.set_ex(&key, "1", 30).await?;
    let shared: bool = chat.exists(&key).await?;
    let removed: u64 = batch.del(&key).await?;
    anyhow::ensure!(
        !shared && removed == 1,
        "chat requires an isolated Redis database"
    );
    Ok(())
}
