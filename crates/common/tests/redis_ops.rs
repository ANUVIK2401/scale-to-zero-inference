//! Integration tests against REDIS_TEST_URL (default redis://127.0.0.1:6379/15; skipped when unusable).

use common::keys;
use common::redis_ops::{complete_job, ensure_group, set_terminal, Completion, CompletionOutcome};
use common::test_redis::test_redis;
use common::JobStatus;
use redis::AsyncCommands;

fn completion(output: &str) -> Completion {
    Completion {
        output: output.into(),
        prompt_tokens: 3,
        completion_tokens: 5,
        first_token_at: 10,
        finished_at: 20,
        worker: "w1".into(),
    }
}

#[tokio::test]
async fn ensure_group_is_idempotent() {
    let Some(mut con) = test_redis().await else {
        return;
    };
    ensure_group(&mut con).await.unwrap();
    ensure_group(&mut con).await.unwrap();
    let groups: redis::streams::StreamInfoGroupsReply =
        con.xinfo_groups(keys::STREAM).await.unwrap();
    assert_eq!(groups.groups.len(), 1);
    assert_eq!(groups.groups[0].name, keys::GROUP);
}

#[tokio::test]
async fn second_completion_loses() {
    let Some(mut con) = test_redis().await else {
        return;
    };
    let k = keys::job("j1");
    let _: () = con.hset(&k, "status", "running").await.unwrap();
    assert_eq!(
        complete_job(&mut con, "j1", &completion("first"))
            .await
            .unwrap(),
        CompletionOutcome::Won
    );
    assert_eq!(
        complete_job(&mut con, "j1", &completion("second"))
            .await
            .unwrap(),
        CompletionOutcome::Lost
    );
    let out: String = con.hget(&k, "output").await.unwrap();
    assert_eq!(out, "first", "loser must not overwrite the winner");
    let duplicates: u64 = con.hget(&k, "duplicate_completions").await.unwrap();
    assert_eq!(duplicates, 1);
}

#[tokio::test]
async fn completion_of_missing_job_does_not_create_it() {
    let Some(mut con) = test_redis().await else {
        return;
    };
    assert_eq!(
        complete_job(&mut con, "gone", &completion("x"))
            .await
            .unwrap(),
        CompletionOutcome::Missing
    );
    let exists: bool = con.exists(keys::job("gone")).await.unwrap();
    assert!(!exists);
}

#[tokio::test]
async fn set_terminal_never_overwrites_done() {
    let Some(mut con) = test_redis().await else {
        return;
    };
    let _: () = con.hset(keys::job("a"), "status", "running").await.unwrap();
    assert!(set_terminal(&mut con, "a", JobStatus::Failed, "bad", 5)
        .await
        .unwrap());
    let st: String = con.hget(keys::job("a"), "status").await.unwrap();
    assert_eq!(st, "failed");
    let _: () = con.hset(keys::job("b"), "status", "running").await.unwrap();
    complete_job(&mut con, "b", &completion("ok"))
        .await
        .unwrap();
    assert!(!set_terminal(&mut con, "b", JobStatus::Dead, "late", 6)
        .await
        .unwrap());
    let st: String = con.hget(keys::job("b"), "status").await.unwrap();
    assert_eq!(st, "done");
}

#[tokio::test]
async fn start_attempt_cannot_reopen_or_recreate_job() {
    let Some(mut con) = test_redis().await else {
        return;
    };
    let key = keys::job("raced");
    let _: () = con.hset(&key, "status", "queued").await.unwrap();
    assert!(common::redis_ops::start_attempt(&mut con, "raced", "w1", 8)
        .await
        .unwrap());
    assert_eq!(
        complete_job(&mut con, "raced", &completion("winner"))
            .await
            .unwrap(),
        CompletionOutcome::Won
    );
    assert!(
        !common::redis_ops::start_attempt(&mut con, "raced", "w2", 21)
            .await
            .unwrap()
    );
    assert!(
        !common::redis_ops::start_attempt(&mut con, "gone", "w2", 21)
            .await
            .unwrap()
    );
    let actual: (String, u32, String) = redis::cmd("HMGET")
        .arg(&key)
        .arg(&["status", "attempts", "output"])
        .query_async(&mut con)
        .await
        .unwrap();
    assert_eq!(actual, ("done".into(), 1, "winner".into()));
    let exists: bool = con.exists(keys::job("gone")).await.unwrap();
    assert!(!exists);
}
