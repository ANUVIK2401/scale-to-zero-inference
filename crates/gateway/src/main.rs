//! gateway binary.

use anyhow::Context;
use common::GatewayConfig;
use gateway::{metrics_handle, poll_queue, router, AppState};
use tokio_util::sync::CancellationToken;

#[tokio::main]
async fn main() -> anyhow::Result<()> {
    if std::env::args().any(|a| a == "--version" || a == "-V") {
        println!("gateway {}", common::VERSION);
        return Ok(());
    }
    tracing_subscriber::fmt()
        .with_env_filter(
            tracing_subscriber::EnvFilter::try_from_default_env().unwrap_or_else(|_| "info".into()),
        )
        .init();
    let cfg = GatewayConfig::from_env().context("config")?;
    let client = redis::Client::open(cfg.redis_url.as_str()).context("redis url")?;
    let mut con = client
        .get_connection_manager()
        .await
        .context("redis connect")?;
    common::redis_ops::ensure_group(&mut con)
        .await
        .context("ensure consumer group")?;

    let cancel = CancellationToken::new();
    let poller = tokio::spawn(poll_queue(con.clone(), cancel.clone()));
    let state = AppState {
        redis: con,
        cfg: cfg.clone(),
        metrics: metrics_handle(),
    };
    let listener = tokio::net::TcpListener::bind(&cfg.listen_addr)
        .await
        .context("bind")?;
    tracing::info!(addr = %cfg.listen_addr, version = common::VERSION, "gateway listening");
    axum::serve(listener, router(state))
        .with_graceful_shutdown(shutdown_signal())
        .await
        .context("serve")?;
    cancel.cancel();
    poller.await.context("poller join")?;
    tracing::info!("gateway stopped");
    Ok(())
}

/// Resolves on SIGTERM or Ctrl-C.
async fn shutdown_signal() {
    let ctrl_c = async {
        if let Err(e) = tokio::signal::ctrl_c().await {
            tracing::error!(error = %e, "ctrl-c handler failed");
        }
    };
    #[cfg(unix)]
    let term = async {
        match tokio::signal::unix::signal(tokio::signal::unix::SignalKind::terminate()) {
            Ok(mut s) => {
                s.recv().await;
            }
            Err(e) => {
                tracing::error!(error = %e, "SIGTERM handler failed");
                std::future::pending::<()>().await
            }
        }
    };
    #[cfg(not(unix))]
    let term = std::future::pending::<()>();
    tokio::select! { _ = ctrl_c => {}, _ = term => {} }
    tracing::info!("shutdown signal received");
}
