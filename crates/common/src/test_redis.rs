//! Test support: one isolated Redis database for integration tests.
//!
//! Safety rules: tests only touch `REDIS_TEST_URL` (default `redis://127.0.0.1:6379/15`) and only
//! ever run `FLUSHDB` on that one database, never `FLUSHALL`. Database 0, or a URL equal to
//! `REDIS_URL` (same host:port and same database), makes the tests skip. Tests share one database,
//! so they serialize on a process-wide lock held by [`TestRedis`].

use redis::aio::{ConnectionLike, MultiplexedConnection};
use std::ops::{Deref, DerefMut};
use tokio::sync::{Mutex, MutexGuard};

pub const DEFAULT_TEST_URL: &str = "redis://127.0.0.1:6379/15";

static LOCK: Mutex<()> = Mutex::const_new(());

/// What the environment asks for: run against `url`, or skip with a reason.
#[derive(Debug, PartialEq, Eq)]
pub enum Plan {
    Run { url: String },
    Skip(String),
}

/// (host:port or socket path, database number), with `localhost` folded into `127.0.0.1`.
fn target(url: &str) -> Result<(String, i64), String> {
    let client = redis::Client::open(url).map_err(|e| format!("invalid URL {url:?}: {e}"))?;
    let info = client.get_connection_info();
    let addr = info.addr().to_string().replace("localhost", "127.0.0.1");
    Ok((addr, info.redis_settings().db()))
}

/// Pure decision from the two env values, so it can be unit tested without touching Redis.
pub fn plan(test_url: Option<&str>, main_url: Option<&str>) -> Plan {
    let url = test_url.unwrap_or(DEFAULT_TEST_URL);
    let (addr, db) = match target(url) {
        Ok(t) => t,
        Err(e) => return Plan::Skip(format!("REDIS_TEST_URL: {e}")),
    };
    if db == 0 {
        return Plan::Skip(format!(
            "REDIS_TEST_URL={url} uses database 0; use a scratch database 1-15"
        ));
    }
    if let Some((main_addr, main_db)) = main_url.and_then(|m| target(m).ok()) {
        if (main_addr, main_db) == (addr, db) {
            return Plan::Skip(format!("REDIS_TEST_URL={url} is the same as REDIS_URL"));
        }
    }
    Plan::Run {
        url: url.to_string(),
    }
}

/// Connection to the scratch database, flushed on creation. Holds the lock until dropped, so drop it
/// before calling `test_redis()` again in the same test (a second call would wait forever). Never move it
/// into a spawned task that can finish early: the lock would release while the test still reads.
pub struct TestRedis {
    con: MultiplexedConnection,
    /// URL of the scratch database, for components that open their own connections.
    pub url: String,
    _guard: MutexGuard<'static, ()>,
}

impl Deref for TestRedis {
    type Target = MultiplexedConnection;
    fn deref(&self) -> &Self::Target {
        &self.con
    }
}

impl DerefMut for TestRedis {
    fn deref_mut(&mut self) -> &mut Self::Target {
        &mut self.con
    }
}

/// Lets `TestRedis` be passed to helpers that are generic over `ConnectionLike`.
impl ConnectionLike for TestRedis {
    fn req_packed_command<'a>(
        &'a mut self,
        cmd: &'a redis::Cmd,
    ) -> redis::RedisFuture<'a, redis::Value> {
        self.con.req_packed_command(cmd)
    }

    fn req_packed_commands<'a>(
        &'a mut self,
        cmd: &'a redis::Pipeline,
        offset: usize,
        count: usize,
    ) -> redis::RedisFuture<'a, Vec<redis::Value>> {
        self.con.req_packed_commands(cmd, offset, count)
    }

    fn get_db(&self) -> i64 {
        self.con.get_db()
    }
}

/// `None` (with a stderr note) when tests should skip. If `REDIS_TEST_URL` is set explicitly but
/// unusable this panics, so CI never passes vacuously. With the default URL and no Redis, it skips.
pub async fn test_redis() -> Option<TestRedis> {
    let explicit = std::env::var("REDIS_TEST_URL").ok();
    let main_url = std::env::var("REDIS_URL").ok();
    let url = match plan(explicit.as_deref(), main_url.as_deref()) {
        Plan::Run { url } => url,
        Plan::Skip(why) => {
            eprintln!("SKIP redis integration test: {why}");
            return None;
        }
    };
    let guard = LOCK.lock().await;
    let connect = async {
        let client = redis::Client::open(url.as_str())?;
        let mut con = client.get_multiplexed_async_connection().await?;
        let _: () = redis::cmd("FLUSHDB").query_async(&mut con).await?;
        redis::RedisResult::Ok(con)
    };
    match connect.await {
        Ok(con) => Some(TestRedis {
            con,
            url,
            _guard: guard,
        }),
        Err(e) if explicit.is_some() => panic!("REDIS_TEST_URL={url} set but unusable: {e}"),
        Err(e) => {
            eprintln!("SKIP redis integration test: {url} unreachable ({e})");
            None
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn skip_reason(p: Plan) -> String {
        match p {
            Plan::Skip(s) => s,
            Plan::Run { url } => panic!("expected skip, got run {url}"),
        }
    }

    #[test]
    fn default_is_db_15() {
        assert_eq!(
            plan(None, None),
            Plan::Run {
                url: "redis://127.0.0.1:6379/15".into()
            }
        );
    }

    #[test]
    fn explicit_scratch_db_runs() {
        let p = plan(
            Some("redis://10.0.0.5:6380/3"),
            Some("redis://10.0.0.5:6380"),
        );
        assert_eq!(
            p,
            Plan::Run {
                url: "redis://10.0.0.5:6380/3".into()
            }
        );
    }

    #[test]
    fn db_zero_skips_even_without_path() {
        assert!(skip_reason(plan(Some("redis://127.0.0.1:6379"), None)).contains("database 0"));
        assert!(skip_reason(plan(Some("redis://127.0.0.1:6379/0"), None)).contains("database 0"));
    }

    #[test]
    fn same_as_main_url_skips() {
        let r = skip_reason(plan(
            Some("redis://localhost:6379/15"),
            Some("redis://127.0.0.1:6379/15"),
        ));
        assert!(r.contains("same as REDIS_URL"), "{r}");
    }

    #[test]
    fn same_server_different_db_runs() {
        assert!(matches!(
            plan(None, Some("redis://127.0.0.1:6379")),
            Plan::Run { .. }
        ));
    }

    #[test]
    fn invalid_url_skips() {
        assert!(skip_reason(plan(Some("not a url"), None)).contains("REDIS_TEST_URL"));
    }
}
