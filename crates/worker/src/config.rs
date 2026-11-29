//! Worker configuration from environment variables (ARCHITECTURE P2.1).

use common::config::{env_lookup, parse_or, ConfigError};
use std::time::Duration;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum BackendKind {
    /// Ollama: also confirm the model is present via `/api/tags`.
    Ollama,
    /// Any other OpenAI-compatible server (vLLM, llm-d-inference-sim).
    OpenAi,
}

#[derive(Debug, Clone, PartialEq)]
pub struct WorkerConfig {
    pub redis_url: String,
    pub worker_id: String,
    pub listen_addr: String,
    pub backend_url: String,
    pub backend_health_path: String,
    pub backend_kind: BackendKind,
    /// The worker serves exactly this model; the client's `model` field is ignored.
    pub model: String,
    pub concurrency: usize,
    pub prefetch: usize,
    pub visibility_timeout: Duration,
    pub max_attempts: u32,
    pub drain_timeout: Duration,
    pub request_timeout: Duration,
    pub reclaim_interval: Duration,
    pub env: String,
}

impl WorkerConfig {
    pub fn from_env() -> Result<Self, ConfigError> {
        Self::from_lookup(&env_lookup)
    }

    pub fn from_lookup(l: &impl Fn(&str) -> Option<String>) -> Result<Self, ConfigError> {
        let kind: String = parse_or(l, "BACKEND_KIND", "ollama".to_string())?;
        let backend_kind = match kind.as_str() {
            "ollama" => BackendKind::Ollama,
            "openai" | "vllm" | "sim" => BackendKind::OpenAi,
            _ => {
                return Err(ConfigError {
                    key: "BACKEND_KIND".into(),
                    value: kind,
                })
            }
        };
        let default_id = format!("w-{}", uuid::Uuid::now_v7().simple());
        let cfg = Self {
            redis_url: parse_or(l, "REDIS_URL", "redis://127.0.0.1:6379".to_string())?,
            worker_id: parse_or(l, "WORKER_ID", default_id)?,
            listen_addr: parse_or(l, "LISTEN_ADDR", "0.0.0.0:9090".to_string())?,
            backend_url: parse_or(l, "BACKEND_URL", "http://127.0.0.1:11434".to_string())?,
            backend_health_path: parse_or(l, "BACKEND_HEALTH_PATH", "/".to_string())?,
            backend_kind,
            model: parse_or(l, "MODEL", "qwen2.5:0.5b".to_string())?,
            concurrency: parse_or(l, "WORKER_CONCURRENCY", 1)?,
            prefetch: parse_or(l, "WORKER_PREFETCH", 1)?,
            visibility_timeout: Duration::from_millis(parse_or(
                l,
                "VISIBILITY_TIMEOUT_MS",
                120_000,
            )?),
            max_attempts: parse_or(l, "MAX_ATTEMPTS", 3)?,
            drain_timeout: Duration::from_secs(parse_or(l, "DRAIN_TIMEOUT", 300)?),
            request_timeout: Duration::from_secs(parse_or(l, "REQUEST_TIMEOUT", 300)?),
            reclaim_interval: Duration::from_millis(parse_or(l, "RECLAIM_INTERVAL_MS", 15_000)?),
            env: parse_or(l, "WORKER_ENV", "local".to_string())?,
        };
        if cfg.concurrency == 0 {
            return Err(ConfigError {
                key: "WORKER_CONCURRENCY".into(),
                value: "0".into(),
            });
        }
        if cfg.prefetch == 0 {
            return Err(ConfigError {
                key: "WORKER_PREFETCH".into(),
                value: "0".into(),
            });
        }
        if cfg.max_attempts == 0 {
            return Err(ConfigError {
                key: "MAX_ATTEMPTS".into(),
                value: "0".into(),
            });
        }
        Ok(cfg)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn defaults() {
        let c = WorkerConfig::from_lookup(&|_| None).unwrap();
        assert_eq!(c.backend_kind, BackendKind::Ollama);
        assert_eq!(c.backend_health_path, "/");
        assert_eq!((c.concurrency, c.prefetch, c.max_attempts), (1, 1, 3));
        assert_eq!(c.visibility_timeout, Duration::from_secs(120));
        assert!(c.worker_id.starts_with("w-"));
    }

    #[test]
    fn vllm_and_validation() {
        let l = |k: &str| match k {
            "BACKEND_KIND" => Some("vllm".to_string()),
            "BACKEND_HEALTH_PATH" => Some("/health".to_string()),
            _ => None,
        };
        let c = WorkerConfig::from_lookup(&l).unwrap();
        assert_eq!(
            (c.backend_kind, c.backend_health_path.as_str()),
            (BackendKind::OpenAi, "/health")
        );
        let zero = |k: &str| (k == "WORKER_CONCURRENCY").then(|| "0".to_string());
        assert_eq!(
            WorkerConfig::from_lookup(&zero).unwrap_err().key,
            "WORKER_CONCURRENCY"
        );
        let bad = |k: &str| (k == "BACKEND_KIND").then(|| "tgi".to_string());
        assert!(WorkerConfig::from_lookup(&bad).is_err());
    }
}
