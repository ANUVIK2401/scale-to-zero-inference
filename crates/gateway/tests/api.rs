//! Gateway integration tests against REDIS_TEST_URL (default redis://127.0.0.1:6379/15; skipped when unusable). Tests share the scratch DB from REDIS_TEST_URL and serialize.

use axum::body::Body;
use axum::http::{Request, StatusCode};
use axum::Router;
use common::redis_ops::{complete_job, ensure_group, Completion};
use common::test_redis::{test_redis, TestRedis};
use common::{keys, GatewayConfig};
use gateway::{metrics_handle, router, AppState};
use http_body_util::BodyExt;
use redis::AsyncCommands;
use serde_json::{json, Value};
use std::time::Duration;
use tower::ServiceExt;

async fn setup(max_queue: u64, sync_timeout: Duration) -> Option<(Router, TestRedis)> {
    let mut raw = test_redis().await?;
    let mut con = redis::Client::open(raw.url.as_str())
        .unwrap()
        .get_connection_manager()
        .await
        .unwrap();
    ensure_group(&mut con).await.unwrap();
    let cfg = GatewayConfig {
        max_queue,
        sync_timeout,
        ..GatewayConfig::from_lookup(&|_| None).unwrap()
    };
    let _: () = redis::cmd("PING").query_async(&mut raw).await.unwrap();
    Some((
        router(AppState {
            redis: con,
            cfg,
            metrics: metrics_handle(),
        }),
        raw,
    ))
}

fn job_body() -> Value {
    json!({ "messages": [{ "role": "user", "content": "hello" }], "max_tokens": 8 })
}

async fn call(app: &Router, req: Request<Body>) -> (StatusCode, axum::http::HeaderMap, Value) {
    let resp = app.clone().oneshot(req).await.unwrap();
    let (parts, body) = resp.into_parts();
    let bytes = body.collect().await.unwrap().to_bytes();
    let v = serde_json::from_slice(&bytes)
        .unwrap_or(Value::String(String::from_utf8_lossy(&bytes).into()));
    (parts.status, parts.headers, v)
}

fn post(path: &str, body: &Value, idem: Option<&str>) -> Request<Body> {
    let mut b = Request::post(path).header("content-type", "application/json");
    if let Some(k) = idem {
        b = b.header("idempotency-key", k);
    }
    b.body(Body::from(body.to_string())).unwrap()
}

fn get(path: &str) -> Request<Body> {
    Request::get(path).body(Body::empty()).unwrap()
}

fn done(output: &str) -> Completion {
    Completion {
        output: output.into(),
        prompt_tokens: 2,
        completion_tokens: 3,
        first_token_at: 1,
        finished_at: 2,
        worker: "t".into(),
    }
}

#[tokio::test]
async fn submit_writes_hash_and_stream_entry() {
    let Some((app, mut con)) = setup(1000, Duration::from_secs(1)).await else {
        return;
    };
    let (status, headers, v) = call(&app, post("/v1/jobs", &job_body(), None)).await;
    assert_eq!(status, StatusCode::ACCEPTED);
    let id = v["job_id"].as_str().unwrap().to_string();
    assert_eq!(v["status_url"], format!("/v1/jobs/{id}"));
    assert_eq!(headers["location"], format!("/v1/jobs/{id}"));
    let st: String = con.hget(keys::job(&id), "status").await.unwrap();
    assert_eq!(st, "queued");
    let ttl: i64 = con.ttl(keys::job(&id)).await.unwrap();
    assert!(ttl > 0 && ttl <= keys::JOB_TTL_SECS as i64);
    let entries: redis::streams::StreamRangeReply = con.xrange_all(keys::STREAM).await.unwrap();
    assert_eq!(entries.ids.len(), 1);
    assert_eq!(
        entries.ids[0].get::<String>("job_id").as_deref(),
        Some(id.as_str())
    );
}

#[tokio::test]
async fn invalid_payload_is_400_and_not_queued() {
    let Some((app, mut con)) = setup(1000, Duration::from_secs(1)).await else {
        return;
    };
    let (status, _, v) = call(&app, post("/v1/jobs", &json!({ "messages": [] }), None)).await;
    assert_eq!(status, StatusCode::BAD_REQUEST);
    assert!(v["error"].as_str().unwrap().contains("messages"));
    let n: u64 = con.xlen(keys::STREAM).await.unwrap();
    assert_eq!(n, 0);
}

#[tokio::test]
async fn idempotency_key_returns_same_job() {
    let Some((app, mut con)) = setup(1000, Duration::from_secs(1)).await else {
        return;
    };
    let (_, _, a) = call(&app, post("/v1/jobs", &job_body(), Some("k-1"))).await;
    let (_, _, b) = call(&app, post("/v1/jobs", &job_body(), Some("k-1"))).await;
    let (_, _, c) = call(&app, post("/v1/jobs", &job_body(), Some("k-2"))).await;
    assert_eq!(a["job_id"], b["job_id"]);
    assert_ne!(a["job_id"], c["job_id"]);
    let n: u64 = con.xlen(keys::STREAM).await.unwrap();
    assert_eq!(n, 2, "duplicate key must not enqueue twice");
    let (status, _, _) = call(&app, post("/v1/jobs", &job_body(), Some(&"x".repeat(200)))).await;
    assert_eq!(status, StatusCode::BAD_REQUEST);
}

#[tokio::test]
async fn backlog_over_max_queue_is_429() {
    let Some((app, _con)) = setup(1, Duration::from_secs(1)).await else {
        return;
    };
    for _ in 0..2 {
        let (status, _, _) = call(&app, post("/v1/jobs", &job_body(), None)).await;
        assert_eq!(status, StatusCode::ACCEPTED);
    }
    let (status, headers, _) = call(&app, post("/v1/jobs", &job_body(), None)).await;
    assert_eq!(status, StatusCode::TOO_MANY_REQUESTS, "lag 2 > MAX_QUEUE 1");
    assert!(headers.contains_key("retry-after"));
}

#[tokio::test]
async fn long_poll_returns_when_job_finishes() {
    let Some((app, con)) = setup(1000, Duration::from_secs(1)).await else {
        return;
    };
    let (status, _, _) = call(&app, get("/v1/jobs/nope")).await;
    assert_eq!(status, StatusCode::NOT_FOUND);
    let (_, _, v) = call(&app, post("/v1/jobs", &job_body(), None)).await;
    let id = v["job_id"].as_str().unwrap().to_string();
    let (_, _, now) = call(&app, get(&format!("/v1/jobs/{id}"))).await;
    assert_eq!(now["status"], "queued");
    let id2 = id.clone();
    let mut bg = (*con).clone(); // keep the lock guard in this test, not in the task
    tokio::spawn(async move {
        tokio::time::sleep(Duration::from_millis(500)).await;
        complete_job(&mut bg, &id2, &done("hi")).await.unwrap();
    });
    let start = std::time::Instant::now();
    let (_, _, waited) = call(&app, get(&format!("/v1/jobs/{id}?wait=10"))).await;
    assert_eq!(waited["status"], "done", "body: {waited}");
    assert_eq!(waited["output"], "hi");
    assert!(
        start.elapsed() < Duration::from_secs(5),
        "must return on completion, not at the cap"
    );
}

/// Completes the first job that appears in the stream.
async fn complete_first_job(mut con: redis::aio::MultiplexedConnection) {
    for _ in 0..50 {
        let r: redis::streams::StreamRangeReply = con.xrange_all(keys::STREAM).await.unwrap();
        if let Some(e) = r.ids.first() {
            let id: String = e.get("job_id").unwrap();
            complete_job(&mut con, &id, &done("pong")).await.unwrap();
            return;
        }
        tokio::time::sleep(Duration::from_millis(50)).await;
    }
}

#[tokio::test]
async fn chat_completions_sync_and_timeout() {
    let Some((app, con)) = setup(1000, Duration::from_secs(5)).await else {
        return;
    };
    tokio::spawn(complete_first_job((*con).clone()));
    let (status, _, v) = call(&app, post("/v1/chat/completions", &job_body(), None)).await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(v["object"], "chat.completion");
    assert_eq!(v["choices"][0]["message"]["content"], "pong");
    assert_eq!(v["usage"]["total_tokens"], 5);
    drop(con); // release the shared scratch DB lock before the second setup

    let Some((app, _con)) = setup(1000, Duration::from_secs(1)).await else {
        return;
    };
    let (status, headers, v) = call(&app, post("/v1/chat/completions", &job_body(), None)).await;
    assert_eq!(status, StatusCode::ACCEPTED, "no worker: falls back to 202");
    assert!(headers["location"]
        .to_str()
        .unwrap()
        .starts_with("/v1/jobs/"));
    assert!(v["job_id"].is_string());
}

#[tokio::test]
async fn metrics_and_healthz() {
    let Some((app, _con)) = setup(1000, Duration::from_secs(1)).await else {
        return;
    };
    call(&app, post("/v1/jobs", &job_body(), None)).await;
    let (status, _, _) = call(&app, get("/healthz")).await;
    assert_eq!(status, StatusCode::OK);
    metrics::gauge!("queue_lag").set(1.0);
    let (_, _, body) = call(&app, get("/metrics")).await;
    let text = body.as_str().unwrap();
    for name in [
        "gateway_jobs_submitted_total",
        "gateway_http_request_seconds",
        "queue_lag",
    ] {
        assert!(text.contains(name), "missing {name}");
    }
}

#[tokio::test]
async fn hybrid_chat_timeout_has_pollable_location() {
    let Some(mut raw) = test_redis().await else {
        return;
    };
    let redis = redis::Client::open(raw.url.as_str())
        .unwrap()
        .get_connection_manager()
        .await
        .unwrap();
    ensure_group(&mut raw).await.unwrap();
    let state = AppState {
        redis,
        cfg: GatewayConfig {
            sync_timeout: Duration::ZERO,
            ..GatewayConfig::from_lookup(&|_| None).unwrap()
        },
        metrics: metrics_handle(),
    };
    let app = gateway::hybrid_router(state.clone(), state);
    let (status, headers, body) = call(&app, post("/v1/chat/completions", &job_body(), None)).await;
    assert_eq!(status, StatusCode::ACCEPTED);
    let location = headers["location"].to_str().unwrap();
    assert!(location.starts_with("/v1/chat/jobs/"));
    assert_eq!(body["status_url"], location);
    assert_eq!(call(&app, get(location)).await.2["job_id"], body["job_id"]);
}

#[tokio::test]
async fn same_database_cannot_serve_both_pools() {
    let Some(raw) = test_redis().await else {
        return;
    };
    let client = redis::Client::open(raw.url.as_str()).unwrap();
    let mut a = client.get_connection_manager().await.unwrap();
    let mut b = client.get_connection_manager().await.unwrap();
    assert!(gateway::ensure_isolated(&mut a, &mut b).await.is_err());
}
