//! worker binary: HTTP for /metrics, /healthz and /drain, plus the consumer from the library.

use anyhow::Context;
use axum::routing::get;
use axum::Router;
use metrics_exporter_prometheus::{Matcher, PrometheusBuilder};
use tokio_util::sync::CancellationToken;
use worker::config::WorkerConfig;

const LATENCY_BUCKETS: &[f64] = &[
    0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0, 60.0, 120.0, 300.0,
];

#[tokio::main]
async fn main() -> anyhow::Result<()> {
    if std::env::args().any(|a| a == "--version" || a == "-V") {
        println!("worker {}", common::VERSION);
        return Ok(());
    }
    tracing_subscriber::fmt()
        .with_env_filter(
            tracing_subscriber::EnvFilter::try_from_default_env().unwrap_or_else(|_| "info".into()),
        )
        .init();
    let cfg = WorkerConfig::from_env().context("config")?;
    let handle = PrometheusBuilder::new()
        .set_buckets_for_metric(Matcher::Suffix("_seconds".into()), LATENCY_BUCKETS)
        .context("buckets")?
        .install_recorder()
        .context("metrics recorder")?;

    let cancel = CancellationToken::new();
    let drain = cancel.clone();
    let app = Router::new()
        .route("/metrics", get(move || std::future::ready(handle.render())))
        .route("/healthz", get(|| async { "ok" }))
        .route(
            "/drain",
            get(move || async move {
                drain.cancel();
                (axum::http::StatusCode::ACCEPTED, "draining")
            })
            .post(|| async { (axum::http::StatusCode::METHOD_NOT_ALLOWED, "use GET") }),
        );
    let listener = tokio::net::TcpListener::bind(&cfg.listen_addr)
        .await
        .context("bind")?;
    let http_stop = CancellationToken::new();
    let http_stop2 = http_stop.clone();
    let server = tokio::spawn(async move {
        axum::serve(listener, app)
            .with_graceful_shutdown(http_stop2.cancelled_owned())
            .await
    });
    tokio::spawn(on_sigterm(cancel.clone()));
    tracing::info!(worker_id = %cfg.worker_id, version = common::VERSION, env = %cfg.env, "worker starting");

    let ctx = worker::run(cfg, cancel).await?;
    let [done, failed, reclaimed, dlq, dup] = ctx.stats.snapshot();
    tracing::info!(
        done,
        failed,
        reclaimed,
        dlq,
        duplicates = dup,
        "worker stopped"
    );
    http_stop.cancel();
    server.await.context("http join")?.context("http serve")?;
    Ok(())
}

async fn on_sigterm(cancel: CancellationToken) {
    #[cfg(unix)]
    {
        use tokio::signal::unix::{signal, SignalKind};
        match signal(SignalKind::terminate()) {
            Ok(mut s) => {
                tokio::select! { _ = s.recv() => {}, _ = tokio::signal::ctrl_c() => {} }
            }
            Err(e) => {
                tracing::error!(error = %e, "SIGTERM handler failed");
                let _ = tokio::signal::ctrl_c().await;
            }
        }
    }
    #[cfg(not(unix))]
    let _ = tokio::signal::ctrl_c().await;
    tracing::info!("shutdown signal received; draining");
    cancel.cancel();
}
