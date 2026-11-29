//! Redis access for the gateway: create jobs, load job views, read queue depth.

use common::{keys, now_ms, Job, JobPayload, JobStatus, Timings};
use redis::aio::ConnectionManager;
use redis::AsyncCommands;
use std::collections::HashMap;

/// Undelivered (lag) and delivered-but-unacked (pending) entries of the `workers` group.
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq)]
pub struct QueueDepth {
    pub lag: u64,
    pub pending: u64,
}

impl QueueDepth {
    pub fn total(self) -> u64 {
        self.lag + self.pending
    }
}

pub async fn queue_depth(con: &mut ConnectionManager) -> redis::RedisResult<QueueDepth> {
    let reply: redis::streams::StreamInfoGroupsReply = con.xinfo_groups(keys::STREAM).await?;
    let Some(g) = reply.groups.into_iter().find(|g| g.name == keys::GROUP) else {
        return Ok(QueueDepth::default());
    };
    let lag = match g.lag {
        Some(l) => l as u64,
        // Redis reports nil lag when it cannot compute it; XLEN over-estimates, which is the safe side.
        None => con.xlen(keys::STREAM).await?,
    };
    Ok(QueueDepth {
        lag,
        pending: g.pending as u64,
    })
}

/// Write the job hash (status queued, 24 h TTL) and XADD it to the stream, atomically.
pub async fn create_job(
    con: &mut ConnectionManager,
    job_id: &str,
    payload: &JobPayload,
    created_at: u64,
    stream_maxlen: u64,
) -> redis::RedisResult<()> {
    let key = keys::job(job_id);
    let body = serde_json::to_string(payload).map_err(|e| {
        redis::RedisError::from((
            redis::ErrorKind::Client,
            "payload serialization",
            e.to_string(),
        ))
    })?;
    let enqueued_at = now_ms();
    redis::pipe()
        .atomic()
        .hset_multiple(
            &key,
            &[
                ("status", JobStatus::Queued.as_str().to_string()),
                ("payload", body),
                ("created_at", created_at.to_string()),
                ("enqueued_at", enqueued_at.to_string()),
                ("attempts", "0".to_string()),
            ],
        )
        .expire(&key, keys::JOB_TTL_SECS as i64)
        .cmd("XADD")
        .arg(keys::STREAM)
        .arg("MAXLEN")
        .arg("~")
        .arg(stream_maxlen)
        .arg("*")
        .arg("job_id")
        .arg(job_id)
        .arg("enqueued_at")
        .arg(enqueued_at)
        .exec_async(con)
        .await
}

pub async fn load_job(
    con: &mut ConnectionManager,
    job_id: &str,
) -> redis::RedisResult<Option<Job>> {
    let h: HashMap<String, String> = con.hgetall(keys::job(job_id)).await?;
    Ok(job_from_hash(job_id, &h))
}

/// Build the API view of a job hash. `None` for a missing hash or an unknown status.
pub fn job_from_hash(job_id: &str, h: &HashMap<String, String>) -> Option<Job> {
    let status: JobStatus = h.get("status")?.parse().ok()?;
    let ts = |k: &str| h.get(k).and_then(|v| v.parse::<u64>().ok());
    Some(Job {
        job_id: job_id.to_string(),
        status,
        output: h.get("output").cloned(),
        error: h.get("error").cloned(),
        attempts: h.get("attempts").and_then(|v| v.parse().ok()).unwrap_or(0),
        timings: Timings {
            created_at: ts("created_at"),
            enqueued_at: ts("enqueued_at"),
            claimed_at: ts("claimed_at"),
            first_token_at: ts("first_token_at"),
            finished_at: ts("finished_at"),
        },
    })
}

/// Token counts recorded by the worker, for the OpenAI `usage` block.
pub async fn load_usage(
    con: &mut ConnectionManager,
    job_id: &str,
) -> redis::RedisResult<(u64, u64)> {
    let (p, c): (Option<u64>, Option<u64>) = redis::cmd("HMGET")
        .arg(keys::job(job_id))
        .arg("prompt_tokens")
        .arg("completion_tokens")
        .query_async(con)
        .await?;
    Ok((p.unwrap_or(0), c.unwrap_or(0)))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn job_view_parses_hash() {
        let h: HashMap<String, String> = [
            ("status", "done"),
            ("output", "hi"),
            ("attempts", "2"),
            ("finished_at", "9"),
        ]
        .iter()
        .map(|(k, v)| (k.to_string(), v.to_string()))
        .collect();
        let j = job_from_hash("a", &h).unwrap();
        assert_eq!(
            (j.status, j.attempts, j.output.as_deref()),
            (JobStatus::Done, 2, Some("hi"))
        );
        assert_eq!(j.timings.finished_at, Some(9));
        assert!(job_from_hash("a", &HashMap::new()).is_none());
    }
}
