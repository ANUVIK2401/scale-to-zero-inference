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

/// Bearer credential for BACKEND_URL (Cloud Run identity token). Debug output is redacted.
#[derive(Clone, PartialEq, Eq)]
pub enum BackendAuth {
    /// Fixed token from BACKEND_BEARER_TOKEN.
    Token(String),
    /// Path from BACKEND_BEARER_TOKEN_FILE, re-read on every request so it can be refreshed.
    File(String),
}

impl std::fmt::Debug for BackendAuth {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Self::Token(_) => f.write_str("Token(<redacted>)"),
            Self::File(p) => write!(f, "File({p})"),
        }
    }
}

impl BackendAuth {
    /// The current token, trimmed. Empty or unreadable files are errors.
    pub fn token(&self) -> std::io::Result<String> {
        let t = match self {
            Self::Token(t) => t.trim().to_string(),
            Self::File(p) => std::fs::read_to_string(p)?.trim().to_string(),
        };
        if t.is_empty() {
            return Err(std::io::Error::other("empty bearer token"));
        }
        Ok(t)
    }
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
    /// Total budget for one backend call, including 429 waits and the whole stream.
    pub request_timeout: Duration,
    /// Longest gap allowed between stream chunks once the response has started.
    pub idle_timeout: Duration,
    pub reclaim_interval: Duration,
    pub env: String,
    pub backend_auth: Option<BackendAuth>,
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
        let backend_auth = match (
            l("BACKEND_BEARER_TOKEN").filter(|v| !v.is_empty()),
            l("BACKEND_BEARER_TOKEN_FILE").filter(|v| !v.is_empty()),
        ) {
            (Some(_), Some(_)) => {
                return Err(ConfigError {
                    key: "BACKEND_BEARER_TOKEN_FILE".into(),
                    value: "set together with BACKEND_BEARER_TOKEN".into(),
                })
            }
            (Some(t), None) => Some(BackendAuth::Token(t)),
            (None, Some(p)) => Some(BackendAuth::File(p)),
            (None, None) => None,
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
            // BACKEND_REQUEST_TIMEOUT wins; REQUEST_TIMEOUT is the older name.
            request_timeout: Duration::from_secs(match l("BACKEND_REQUEST_TIMEOUT") {
                Some(_) => parse_or(l, "BACKEND_REQUEST_TIMEOUT", 300)?,
                None => parse_or(l, "REQUEST_TIMEOUT", 300)?,
            }),
            idle_timeout: Duration::from_secs(parse_or(l, "BACKEND_IDLE_TIMEOUT", 60)?),
            reclaim_interval: Duration::from_millis(parse_or(l, "RECLAIM_INTERVAL_MS", 15_000)?),
            env: parse_or(l, "WORKER_ENV", "local".to_string())?,
            backend_auth,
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

    #[test]
    fn bearer_token_env_and_file() {
        assert_eq!(
            WorkerConfig::from_lookup(&|_| None).unwrap().backend_auth,
            None
        );
        let tok = |k: &str| (k == "BACKEND_BEARER_TOKEN").then(|| "abc ".to_string());
        let auth = WorkerConfig::from_lookup(&tok)
            .unwrap()
            .backend_auth
            .unwrap();
        assert_eq!(auth.token().unwrap(), "abc");
        assert!(
            !format!("{auth:?}").contains("abc"),
            "token must be redacted"
        );

        let path = std::env::temp_dir().join(format!("s2z-token-{}", uuid::Uuid::now_v7()));
        std::fs::write(&path, "t1\n").unwrap();
        let p = path.to_string_lossy().to_string();
        let file = |k: &str| (k == "BACKEND_BEARER_TOKEN_FILE").then(|| p.clone());
        let auth = WorkerConfig::from_lookup(&file)
            .unwrap()
            .backend_auth
            .unwrap();
        assert_eq!(auth.token().unwrap(), "t1");
        std::fs::write(&path, "t2").unwrap();
        assert_eq!(auth.token().unwrap(), "t2", "file is re-read");
        std::fs::write(&path, "").unwrap();
        assert!(auth.token().is_err());
        std::fs::remove_file(&path).unwrap();
        assert!(auth.token().is_err());

        let both = |k: &str| {
            k.starts_with("BACKEND_BEARER_TOKEN")
                .then(|| "x".to_string())
        };
        assert!(WorkerConfig::from_lookup(&both).is_err());
    }
}
