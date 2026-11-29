//! Redis operations shared by gateway and worker: consumer group setup and idempotent completion.

use crate::keys;
use redis::aio::ConnectionLike;

/// Create the `workers` consumer group on `jobs` (MKSTREAM). An existing group is fine.
pub async fn ensure_group<C: ConnectionLike + Send>(con: &mut C) -> redis::RedisResult<()> {
    let res: redis::RedisResult<()> = redis::cmd("XGROUP")
        .arg("CREATE")
        .arg(keys::STREAM)
        .arg(keys::GROUP)
        .arg("$")
        .arg("MKSTREAM")
        .query_async(con)
        .await;
    match res {
        Err(e) if e.code() == Some("BUSYGROUP") => Ok(()),
        other => other,
    }
}

/// Sets `done` only if the job is not already `done`. Never recreates an expired hash.
/// Returns 1 = won, 0 = lost (already done), -1 = job hash missing.
const COMPLETE_LUA: &str = r#"
if redis.call('EXISTS', KEYS[1]) == 0 then return -1 end
if redis.call('HGET', KEYS[1], 'status') == 'done' then return 0 end
redis.call('HSET', KEYS[1], 'status', 'done', 'output', ARGV[1],
  'prompt_tokens', ARGV[2], 'completion_tokens', ARGV[3],
  'first_token_at', ARGV[4], 'finished_at', ARGV[5], 'worker', ARGV[6])
redis.call('HDEL', KEYS[1], 'error')
return 1
"#;

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Completion {
    pub output: String,
    pub prompt_tokens: u64,
    pub completion_tokens: u64,
    pub first_token_at: u64,
    pub finished_at: u64,
    pub worker: String,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum CompletionOutcome {
    Won,
    /// Another attempt already completed the job: count as a duplicate completion.
    Lost,
    Missing,
}

pub async fn complete_job<C: ConnectionLike + Send>(
    con: &mut C,
    job_id: &str,
    c: &Completion,
) -> redis::RedisResult<CompletionOutcome> {
    let code: i64 = redis::Script::new(COMPLETE_LUA)
        .key(keys::job(job_id))
        .arg(&c.output)
        .arg(c.prompt_tokens)
        .arg(c.completion_tokens)
        .arg(c.first_token_at)
        .arg(c.finished_at)
        .arg(&c.worker)
        .invoke_async(con)
        .await?;
    Ok(match code {
        1 => CompletionOutcome::Won,
        0 => CompletionOutcome::Lost,
        _ => CompletionOutcome::Missing,
    })
}

/// Sets a terminal non-done status (failed or dead) unless the job is already done.
const SET_TERMINAL_LUA: &str = r#"
if redis.call('EXISTS', KEYS[1]) == 0 then return -1 end
if redis.call('HGET', KEYS[1], 'status') == 'done' then return 0 end
redis.call('HSET', KEYS[1], 'status', ARGV[1], 'error', ARGV[2], 'finished_at', ARGV[3])
return 1
"#;

/// Mark a job `failed` or `dead` with `error`. Returns false if it was already done or is missing.
pub async fn set_terminal<C: ConnectionLike + Send>(
    con: &mut C,
    job_id: &str,
    status: crate::JobStatus,
    error: &str,
    finished_at: u64,
) -> redis::RedisResult<bool> {
    let code: i64 = redis::Script::new(SET_TERMINAL_LUA)
        .key(keys::job(job_id))
        .arg(status.as_str())
        .arg(error)
        .arg(finished_at)
        .invoke_async(con)
        .await?;
    Ok(code == 1)
}

/// Test support: connect to `REDIS_URL` database `db` and flush it. `None` when `REDIS_URL` is unset,
/// so integration tests skip. Panics if `REDIS_URL` is set but unreachable, so tests never pass vacuously.
/// Each test uses its own `db` (0..=15) to avoid interference.
pub async fn test_connection(db: u8) -> Option<redis::aio::MultiplexedConnection> {
    let base = std::env::var("REDIS_URL").ok()?;
    let url = format!("{}/{db}", base.trim_end_matches('/'));
    let connect = async {
        let client = redis::Client::open(url.as_str())?;
        let mut con = client.get_multiplexed_async_connection().await?;
        let _: () = redis::cmd("FLUSHDB").query_async(&mut con).await?;
        redis::RedisResult::Ok(con)
    };
    match connect.await {
        Ok(con) => Some(con),
        Err(e) => panic!("REDIS_URL={url} set but unusable: {e}"),
    }
}
