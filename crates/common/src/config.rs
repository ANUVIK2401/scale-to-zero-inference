//! Configuration from environment variables, with an injectable lookup for tests.

use std::str::FromStr;
use std::time::Duration;

#[derive(Debug, thiserror::Error, PartialEq, Eq)]
#[error("invalid value for {key}: {value:?}")]
pub struct ConfigError {
    pub key: String,
    pub value: String,
}

/// Parse `key` with `lookup`, falling back to `default` when unset or empty.
pub fn parse_or<T: FromStr>(
    lookup: &impl Fn(&str) -> Option<String>,
    key: &str,
    default: T,
) -> Result<T, ConfigError> {
    match lookup(key) {
        Some(v) if !v.trim().is_empty() => v.trim().parse().map_err(|_| ConfigError {
            key: key.to_string(),
            value: v,
        }),
        _ => Ok(default),
    }
}

/// Read from the real process environment.
pub fn env_lookup(key: &str) -> Option<String> {
    std::env::var(key).ok()
}

#[derive(Debug, Clone, PartialEq)]
pub struct GatewayConfig {
    pub redis_url: String,
    pub listen_addr: String,
    /// Reject new jobs with 429 once lag + pending exceeds this.
    pub max_queue: u64,
    /// How long `POST /v1/chat/completions` waits before returning 202.
    pub sync_timeout: Duration,
    /// Approximate MAXLEN for the jobs stream.
    pub stream_maxlen: u64,
}

impl GatewayConfig {
    pub fn from_env() -> Result<Self, ConfigError> {
        Self::from_lookup(&env_lookup)
    }

    pub fn from_lookup(lookup: &impl Fn(&str) -> Option<String>) -> Result<Self, ConfigError> {
        Ok(Self {
            redis_url: parse_or(lookup, "REDIS_URL", "redis://127.0.0.1:6379".to_string())?,
            listen_addr: parse_or(lookup, "LISTEN_ADDR", "0.0.0.0:8080".to_string())?,
            max_queue: parse_or(lookup, "MAX_QUEUE", 1000)?,
            sync_timeout: Duration::from_secs(parse_or(lookup, "SYNC_TIMEOUT", 30)?),
            stream_maxlen: parse_or(lookup, "STREAM_MAXLEN", 100_000)?,
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::collections::HashMap;

    fn lookup_from(pairs: &[(&str, &str)]) -> impl Fn(&str) -> Option<String> {
        let m: HashMap<String, String> = pairs
            .iter()
            .map(|(k, v)| (k.to_string(), v.to_string()))
            .collect();
        move |k| m.get(k).cloned()
    }

    #[test]
    fn defaults_when_unset() {
        let c = GatewayConfig::from_lookup(&lookup_from(&[])).unwrap();
        assert_eq!(c.redis_url, "redis://127.0.0.1:6379");
        assert_eq!(c.max_queue, 1000);
        assert_eq!(c.sync_timeout, Duration::from_secs(30));
    }

    #[test]
    fn overrides_and_empty_values() {
        let c =
            GatewayConfig::from_lookup(&lookup_from(&[("MAX_QUEUE", "5"), ("SYNC_TIMEOUT", "")]))
                .unwrap();
        assert_eq!(c.max_queue, 5);
        assert_eq!(
            c.sync_timeout,
            Duration::from_secs(30),
            "empty falls back to default"
        );
    }

    #[test]
    fn bad_number_is_an_error() {
        let e = GatewayConfig::from_lookup(&lookup_from(&[("MAX_QUEUE", "lots")])).unwrap_err();
        assert_eq!(e.key, "MAX_QUEUE");
    }
}
