//! Worker integration tests: real Redis (REDIS_TEST_URL, skipped when unusable) plus a fake OpenAI
//! streaming backend. Each test owns one Redis DB.

use axum::extract::State;
use axum::http::StatusCode;
use axum::response::{IntoResponse, Response};
use axum::routing::{get, post};
use axum::{Json, Router};
use common::test_redis::test_redis;
use common::{keys, now_ms};
use futures_util::StreamExt;
use redis::AsyncCommands;
use serde_json::json;
use std::collections::VecDeque;
use std::sync::{Arc, Mutex};
use std::time::Duration;
use tokio_util::sync::CancellationToken;
use worker::config::WorkerConfig;

#[derive(Clone, Copy, Debug)]
enum Mode {
    Ok {
        delay_ms: u64,
    },
    Status(u16),
    /// Send headers and one token, then never send another byte.
    Stall,
}

/// Pops one mode per chat call; the last mode repeats.
#[derive(Clone)]
struct Fake(Arc<Mutex<VecDeque<Mode>>>);

impl Fake {
    fn next(&self) -> Mode {
        let mut q = self.0.lock().unwrap();
        if q.len() > 1 {
            q.pop_front().unwrap()
        } else {
            *q.front().unwrap()
        }
    }
}

async fn chat(State(f): State<Fake>) -> Response {
    match f.next() {
        Mode::Status(code) => (StatusCode::from_u16(code).unwrap(), "nope").into_response(),
        Mode::Stall => {
            let first = format!(
                "data: {}\n\n",
                json!({"choices":[{"delta":{"content":"po"}}]})
            );
            let body = futures_util::stream::once(async move { Ok::<_, std::io::Error>(first) })
                .chain(futures_util::stream::pending());
            (
                [("content-type", "text/event-stream")],
                axum::body::Body::from_stream(body),
            )
                .into_response()
        }
        Mode::Ok { delay_ms } => {
            tokio::time::sleep(Duration::from_millis(delay_ms)).await;
            let chunk =
                |t: &str| format!("data: {}\n\n", json!({"choices":[{"delta":{"content":t}}]}));
            let body = format!(
                "{}{}data: {}\n\ndata: [DONE]\n\n",
                chunk("po"),
                chunk("ng"),
                json!({"choices":[],"usage":{"prompt_tokens":4,"completion_tokens":2}})
            );
            ([("content-type", "text/event-stream")], body).into_response()
        }
    }
}

async fn fake_backend(modes: Vec<Mode>) -> String {
    let fake = Fake(Arc::new(Mutex::new(modes.into())));
    let app = Router::new()
        .route("/", get(|| async { "Ollama is running" }))
        .route(
            "/api/tags",
            get(|| async { Json(json!({"models":[{"name":"test-model"}]})) }),
        )
        .route("/v1/chat/completions", post(chat))
        .with_state(fake);
    let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
    let addr = listener.local_addr().unwrap();
    tokio::spawn(async move { axum::serve(listener, app).await.unwrap() });
    format!("http://{addr}")
}

fn config(redis_url: &str, backend: &str, f: impl Fn(&mut WorkerConfig)) -> WorkerConfig {
    let mut c = WorkerConfig::from_lookup(&|_| None).unwrap();
    c.redis_url = redis_url.to_string();
    c.backend_url = backend.to_string();
    c.model = "test-model".into();
    c.reclaim_interval = Duration::from_millis(100);
    c.visibility_timeout = Duration::from_millis(300);
    c.drain_timeout = Duration::from_secs(10);
    f(&mut c);
    c
}

async fn enqueue(con: &mut redis::aio::MultiplexedConnection, id: &str) {
    let payload =
        json!({"messages":[{"role":"user","content":"ping"}],"max_tokens":4,"temperature":0.0});
    let k = keys::job(id);
    let _: () = con
        .hset_multiple(
            &k,
            &[
                ("status", "queued"),
                ("payload", payload.to_string().as_str()),
                ("attempts", "0"),
            ],
        )
        .await
        .unwrap();
    let _: () = con.hset(&k, "enqueued_at", now_ms()).await.unwrap();
    let _: String = con
        .xadd(keys::STREAM, "*", &[("job_id", id)])
        .await
        .unwrap();
}

async fn wait_status(con: &mut redis::aio::MultiplexedConnection, id: &str, want: &str) -> bool {
    for _ in 0..200 {
        let s: Option<String> = con.hget(keys::job(id), "status").await.unwrap();
        if s.as_deref() == Some(want) {
            return true;
        }
        tokio::time::sleep(Duration::from_millis(50)).await;
    }
    false
}

async fn pending(con: &mut redis::aio::MultiplexedConnection) -> u64 {
    let r: redis::streams::StreamPendingReply =
        con.xpending(keys::STREAM, keys::GROUP).await.unwrap();
    r.count() as u64
}

fn start(
    cfg: WorkerConfig,
) -> (
    CancellationToken,
    tokio::task::JoinHandle<anyhow::Result<Arc<worker::Ctx>>>,
) {
    let cancel = CancellationToken::new();
    (cancel.clone(), tokio::spawn(worker::run(cfg, cancel)))
}

#[tokio::test]
async fn success_then_4xx_then_drain_finishes_in_flight() {
    let Some(mut con) = test_redis().await else {
        return;
    };
    let backend = fake_backend(vec![
        Mode::Ok { delay_ms: 0 },
        Mode::Status(400),
        Mode::Ok { delay_ms: 1500 },
    ])
    .await;
    let (cancel, handle) = start(config(&con.url, &backend, |_| {}));
    tokio::time::sleep(Duration::from_millis(300)).await; // group created by worker

    enqueue(&mut con, "ok").await;
    assert!(wait_status(&mut con, "ok", "done").await);
    let h: std::collections::HashMap<String, String> = con.hgetall(keys::job("ok")).await.unwrap();
    assert_eq!(h["output"], "pong");
    assert_eq!(
        (h["prompt_tokens"].as_str(), h["completion_tokens"].as_str()),
        ("4", "2")
    );
    assert!(h["first_token_at"].parse::<u64>().unwrap() >= h["claimed_at"].parse::<u64>().unwrap());

    enqueue(&mut con, "bad").await;
    assert!(wait_status(&mut con, "bad", "failed").await);
    let err: String = con.hget(keys::job("bad"), "error").await.unwrap();
    assert!(err.contains("400"));

    enqueue(&mut con, "slow").await;
    assert!(wait_status(&mut con, "slow", "running").await);
    cancel.cancel();
    let ctx = handle.await.unwrap().unwrap();
    let st: String = con.hget(keys::job("slow"), "status").await.unwrap();
    assert_eq!(
        st, "done",
        "drain must finish the in-flight job before run() returns"
    );
    assert_eq!(pending(&mut con).await, 0, "everything acked");
    assert_eq!(ctx.stats.snapshot()[..2], [2, 1]);
    let ready: Option<u64> = con
        .hget(keys::worker(&ctx.cfg.worker_id), "backend_ready_at")
        .await
        .unwrap();
    assert!(ready.is_some());
}

#[tokio::test]
async fn server_error_is_reclaimed_and_retried() {
    let Some(mut con) = test_redis().await else {
        return;
    };
    let backend = fake_backend(vec![Mode::Status(500), Mode::Ok { delay_ms: 0 }]).await;
    let (cancel, handle) = start(config(&con.url, &backend, |_| {}));
    tokio::time::sleep(Duration::from_millis(300)).await;
    enqueue(&mut con, "flaky").await;
    assert!(wait_status(&mut con, "flaky", "done").await);
    let attempts: u32 = con.hget(keys::job("flaky"), "attempts").await.unwrap();
    assert_eq!(attempts, 2);
    cancel.cancel();
    let ctx = handle.await.unwrap().unwrap();
    assert!(ctx.stats.snapshot()[2] >= 1, "reclaimed counter");
    assert_eq!(pending(&mut con).await, 0);
}

#[tokio::test]
async fn scale_up_429_is_retried_in_place_without_new_attempt() {
    let Some(mut con) = test_redis().await else {
        return;
    };
    let backend = fake_backend(vec![
        Mode::Status(429),
        Mode::Status(429),
        Mode::Ok { delay_ms: 0 },
    ])
    .await;
    let (cancel, handle) = start(config(&con.url, &backend, |c| {
        c.visibility_timeout = Duration::from_secs(30)
    }));
    tokio::time::sleep(Duration::from_millis(300)).await;
    enqueue(&mut con, "cold").await;
    assert!(wait_status(&mut con, "cold", "done").await);
    let attempts: u32 = con.hget(keys::job("cold"), "attempts").await.unwrap();
    assert_eq!(
        attempts, 1,
        "429 while scaling up must not consume an attempt"
    );
    cancel.cancel();
    handle.await.unwrap().unwrap();
}

#[tokio::test]
async fn persistent_429_is_retryable_not_failed() {
    let Some(mut con) = test_redis().await else {
        return;
    };
    let backend = fake_backend(vec![Mode::Status(429)]).await;
    let (cancel, handle) = start(config(&con.url, &backend, |c| {
        c.request_timeout = Duration::from_millis(1500);
        c.max_attempts = 2;
    }));
    tokio::time::sleep(Duration::from_millis(300)).await;
    enqueue(&mut con, "busy").await;
    assert!(wait_status(&mut con, "busy", "dead").await);
    cancel.cancel();
    handle.await.unwrap().unwrap();
}

#[tokio::test]
async fn persistent_errors_go_to_dlq_after_max_attempts() {
    let Some(mut con) = test_redis().await else {
        return;
    };
    let backend = fake_backend(vec![Mode::Status(503)]).await;
    let (cancel, handle) = start(config(&con.url, &backend, |c| c.max_attempts = 2));
    tokio::time::sleep(Duration::from_millis(300)).await;
    enqueue(&mut con, "doomed").await;
    assert!(wait_status(&mut con, "doomed", "dead").await);
    let attempts: u32 = con.hget(keys::job("doomed"), "attempts").await.unwrap();
    assert_eq!(attempts, 2, "exactly MAX_ATTEMPTS tries");
    let dlq: redis::streams::StreamRangeReply = con.xrange_all(keys::DLQ_STREAM).await.unwrap();
    assert_eq!(dlq.ids.len(), 1);
    assert_eq!(
        dlq.ids[0].get::<String>("job_id").as_deref(),
        Some("doomed")
    );
    cancel.cancel();
    let ctx = handle.await.unwrap().unwrap();
    assert_eq!(ctx.stats.snapshot()[3], 1);
    assert_eq!(pending(&mut con).await, 0);
}

#[tokio::test]
async fn slow_job_reclaimed_mid_flight_counts_one_duplicate() {
    let Some(mut con) = test_redis().await else {
        return;
    };
    // Job runs 1.2 s but visibility is 300 ms: the reclaimer re-runs it while the first attempt is live.
    let backend = fake_backend(vec![Mode::Ok { delay_ms: 1200 }]).await;
    let (cancel, handle) = start(config(&con.url, &backend, |c| c.concurrency = 2));
    tokio::time::sleep(Duration::from_millis(300)).await;
    enqueue(&mut con, "dup").await;
    assert!(wait_status(&mut con, "dup", "done").await);
    tokio::time::sleep(Duration::from_millis(1500)).await; // let the second attempt finish
    cancel.cancel();
    let ctx = handle.await.unwrap().unwrap();
    let [done, _, reclaimed, _, dups] = ctx.stats.snapshot();
    assert_eq!(done, 1, "exactly one winning completion");
    assert!(reclaimed >= 1);
    assert_eq!(
        dups, reclaimed,
        "every extra attempt is reported as a duplicate"
    );
    let out: String = con.hget(keys::job("dup"), "output").await.unwrap();
    assert_eq!(out, "pong");
}

#[tokio::test]
async fn stalled_stream_times_out_and_is_reclaimed_to_done() {
    let Some(mut con) = test_redis().await else {
        return;
    };
    // First call sends one token then hangs; the idle timeout must end it so the reclaimer retries.
    let backend = fake_backend(vec![Mode::Stall, Mode::Ok { delay_ms: 0 }]).await;
    let (cancel, handle) = start(config(&con.url, &backend, |c| {
        c.request_timeout = Duration::from_secs(60);
        c.idle_timeout = Duration::from_millis(500);
        c.visibility_timeout = Duration::from_millis(800);
    }));
    tokio::time::sleep(Duration::from_millis(300)).await;
    enqueue(&mut con, "hung").await;
    assert!(
        wait_status(&mut con, "hung", "done").await,
        "hung attempt must be retried to done"
    );
    let attempts: u32 = con.hget(keys::job("hung"), "attempts").await.unwrap();
    assert_eq!(attempts, 2);
    cancel.cancel();
    handle.await.unwrap().unwrap();
    assert_eq!(pending(&mut con).await, 0);
}

#[tokio::test]
async fn total_request_timeout_bounds_a_stalled_stream() {
    let Some(mut con) = test_redis().await else {
        return;
    };
    // Idle timeout is longer than the total timeout, so only the total timeout can end the hang.
    let backend = fake_backend(vec![Mode::Stall, Mode::Ok { delay_ms: 0 }]).await;
    let (cancel, handle) = start(config(&con.url, &backend, |c| {
        c.request_timeout = Duration::from_millis(600);
        c.idle_timeout = Duration::from_secs(60);
        c.visibility_timeout = Duration::from_millis(900);
    }));
    tokio::time::sleep(Duration::from_millis(300)).await;
    enqueue(&mut con, "slowhang").await;
    assert!(wait_status(&mut con, "slowhang", "done").await);
    let attempts: u32 = con.hget(keys::job("slowhang"), "attempts").await.unwrap();
    assert_eq!(attempts, 2);
    cancel.cancel();
    handle.await.unwrap().unwrap();
}

#[tokio::test]
async fn cloudrun_capacity_error_retries_before_reclaim() {
    let Some(mut con) = test_redis().await else {
        return;
    };
    let backend = fake_backend(vec![
        Mode::Status(500),
        Mode::Status(503),
        Mode::Ok { delay_ms: 0 },
    ])
    .await;
    let (cancel, handle) = start(config(&con.url, &backend, |c| {
        c.env = "cloudrun".into();
        c.visibility_timeout = Duration::from_secs(30);
    }));
    tokio::time::sleep(Duration::from_millis(300)).await;
    enqueue(&mut con, "capacity").await;
    tokio::time::sleep(Duration::from_secs(3)).await;
    let status: String = con.hget(keys::job("capacity"), "status").await.unwrap();
    assert_eq!(status, "done");
    let attempts: u32 = con.hget(keys::job("capacity"), "attempts").await.unwrap();
    assert_eq!(attempts, 1);
    assert_eq!(pending(&mut con).await, 0);
    cancel.cancel();
    handle.await.unwrap().unwrap();
}

#[tokio::test]
async fn retry_and_stream_share_one_deadline() {
    let backend = fake_backend(vec![Mode::Status(500), Mode::Stall]).await;
    let cfg = config("redis://127.0.0.1", &backend, |c| {
        c.env = "cloudrun".into();
        c.request_timeout = Duration::from_millis(1600);
        c.idle_timeout = Duration::from_secs(5);
    });
    let http = worker::backend::build_client(&cfg).unwrap();
    let payload = serde_json::from_value(
        json!({"messages":[{"role":"user","content":"ping"}],"max_tokens":8,"temperature":0}),
    )
    .unwrap();
    let result = tokio::time::timeout(
        Duration::from_millis(2250),
        worker::backend::stream_chat(&http, &cfg, &payload),
    )
    .await;
    assert!(matches!(
        result,
        Ok(Err(worker::backend::BackendError::Retryable(_)))
    ));
}
