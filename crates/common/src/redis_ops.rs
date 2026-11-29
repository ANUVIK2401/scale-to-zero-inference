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

const START_ATTEMPT_LUA: &str = r#"
local status = redis.call('HGET', KEYS[1], 'status')
if status ~= 'queued' and status ~= 'running' then return 0 end
redis.call('HINCRBY', KEYS[1], 'attempts', 1)
redis.call('HSET', KEYS[1], 'status', 'running', 'worker', ARGV[1], 'claimed_at', ARGV[2])
return 1
"#;

/// Begin an attempt only while the job is nonterminal.
pub async fn start_attempt<C: ConnectionLike + Send>(
    con: &mut C,
    job_id: &str,
    worker: &str,
    claimed_at: u64,
) -> redis::RedisResult<bool> {
    let started: i64 = redis::Script::new(START_ATTEMPT_LUA)
        .key(keys::job(job_id))
        .arg(worker)
        .arg(claimed_at)
        .invoke_async(con)
        .await?;
    Ok(started == 1)
}

/// Sets `done` only if the job is not already `done`. Never recreates an expired hash.
/// Returns 1 = won, 0 = lost (already done), -1 = job hash missing.
const COMPLETE_LUA: &str = r#"
if redis.call('EXISTS', KEYS[1]) == 0 then return -1 end
if redis.call('HGET', KEYS[1], 'status') == 'done' then
  redis.call('HINCRBY', KEYS[1], 'duplicate_completions', 1)
  return 0
end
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
