//! Job types and the state machine from ARCHITECTURE section 2.3.

use serde::{Deserialize, Serialize};
use std::fmt;
use std::str::FromStr;

/// Upper bound on `max_tokens` a client may request.
pub const MAX_TOKENS_LIMIT: u32 = 4096;
/// Upper bound on total prompt characters across all messages.
pub const MAX_PROMPT_CHARS: usize = 32_768;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum JobStatus {
    Queued,
    Running,
    Done,
    Failed,
    Dead,
}

impl JobStatus {
    pub fn as_str(self) -> &'static str {
        match self {
            Self::Queued => "queued",
            Self::Running => "running",
            Self::Done => "done",
            Self::Failed => "failed",
            Self::Dead => "dead",
        }
    }

    pub fn is_terminal(self) -> bool {
        matches!(self, Self::Done | Self::Failed | Self::Dead)
    }

    /// Allowed edges of the state machine. `Running -> Running` is a reclaim by another worker.
    pub fn can_transition(self, to: JobStatus) -> bool {
        use JobStatus::*;
        matches!(
            (self, to),
            (Queued, Running)
                | (Queued, Dead)
                | (Running, Running)
                | (Running, Done)
                | (Running, Failed)
                | (Running, Queued)
                | (Running, Dead)
        )
    }
}

impl fmt::Display for JobStatus {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(self.as_str())
    }
}

#[derive(Debug, thiserror::Error, PartialEq, Eq)]
#[error("unknown job status: {0}")]
pub struct UnknownStatus(pub String);

impl FromStr for JobStatus {
    type Err = UnknownStatus;
    fn from_str(s: &str) -> Result<Self, Self::Err> {
        match s {
            "queued" => Ok(Self::Queued),
            "running" => Ok(Self::Running),
            "done" => Ok(Self::Done),
            "failed" => Ok(Self::Failed),
            "dead" => Ok(Self::Dead),
            other => Err(UnknownStatus(other.to_string())),
        }
    }
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct Message {
    pub role: String,
    pub content: String,
}

/// Client request body for `POST /v1/jobs` (also the stored `payload` field).
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct JobPayload {
    pub messages: Vec<Message>,
    #[serde(default = "default_max_tokens")]
    pub max_tokens: u32,
    #[serde(default = "default_temperature")]
    pub temperature: f32,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub model: Option<String>,
}

fn default_max_tokens() -> u32 {
    128
}

fn default_temperature() -> f32 {
    0.0
}

#[derive(Debug, thiserror::Error, PartialEq)]
pub enum ValidationError {
    #[error("messages must not be empty")]
    NoMessages,
    #[error("message {0}: role must be system, user or assistant")]
    BadRole(usize),
    #[error("message {0}: content must not be empty")]
    EmptyContent(usize),
    #[error("prompt exceeds {MAX_PROMPT_CHARS} characters")]
    PromptTooLong,
    #[error("max_tokens must be in 1..={MAX_TOKENS_LIMIT}")]
    BadMaxTokens,
    #[error("temperature must be in 0.0..=2.0")]
    BadTemperature,
}

impl JobPayload {
    pub fn validate(&self) -> Result<(), ValidationError> {
        if self.messages.is_empty() {
            return Err(ValidationError::NoMessages);
        }
        let mut total = 0usize;
        for (i, m) in self.messages.iter().enumerate() {
            if !matches!(m.role.as_str(), "system" | "user" | "assistant") {
                return Err(ValidationError::BadRole(i));
            }
            if m.content.trim().is_empty() {
                return Err(ValidationError::EmptyContent(i));
            }
            total += m.content.chars().count();
        }
        if total > MAX_PROMPT_CHARS {
            return Err(ValidationError::PromptTooLong);
        }
        if self.max_tokens == 0 || self.max_tokens > MAX_TOKENS_LIMIT {
            return Err(ValidationError::BadMaxTokens);
        }
        if !(0.0..=2.0).contains(&self.temperature) {
            return Err(ValidationError::BadTemperature);
        }
        Ok(())
    }
}

/// Millisecond Unix timestamps recorded on the job hash.
#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize, Deserialize)]
pub struct Timings {
    pub created_at: Option<u64>,
    pub enqueued_at: Option<u64>,
    pub claimed_at: Option<u64>,
    pub first_token_at: Option<u64>,
    pub finished_at: Option<u64>,
}

/// Job view returned by `GET /v1/jobs/{id}`.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct Job {
    pub job_id: String,
    pub status: JobStatus,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub output: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub error: Option<String>,
    pub attempts: u32,
    pub timings: Timings,
}

/// Current time as Unix milliseconds.
pub fn now_ms() -> u64 {
    std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.as_millis() as u64)
        .unwrap_or(0)
}

#[cfg(test)]
mod tests {
    use super::*;
    use JobStatus::*;

    fn payload(content: &str) -> JobPayload {
        JobPayload {
            messages: vec![Message {
                role: "user".into(),
                content: content.into(),
            }],
            max_tokens: 16,
            temperature: 0.0,
            model: None,
        }
    }

    #[test]
    fn state_machine_edges_match_spec() {
        assert!(Queued.can_transition(Running));
        assert!(Running.can_transition(Done));
        assert!(Running.can_transition(Failed));
        assert!(Running.can_transition(Queued));
        assert!(Running.can_transition(Dead));
        for t in [Queued, Running, Done, Failed, Dead] {
            assert!(!Done.can_transition(t), "done is terminal");
            assert!(!Failed.can_transition(t), "failed is terminal");
            assert!(!Dead.can_transition(t), "dead is terminal");
        }
        assert!(!Queued.can_transition(Done), "must run before done");
    }

    #[test]
    fn status_round_trips_through_str() {
        for s in [Queued, Running, Done, Failed, Dead] {
            assert_eq!(s.as_str().parse::<JobStatus>(), Ok(s));
        }
        assert!("bogus".parse::<JobStatus>().is_err());
        assert!(Done.is_terminal() && !Running.is_terminal());
    }

    #[test]
    fn validation_accepts_good_and_rejects_bad() {
        assert_eq!(payload("hi").validate(), Ok(()));
        let mut p = payload("hi");
        p.messages.clear();
        assert_eq!(p.validate(), Err(ValidationError::NoMessages));
        assert_eq!(
            payload("  ").validate(),
            Err(ValidationError::EmptyContent(0))
        );
        let mut p = payload("hi");
        p.messages[0].role = "tool".into();
        assert_eq!(p.validate(), Err(ValidationError::BadRole(0)));
        let mut p = payload("hi");
        p.max_tokens = 0;
        assert_eq!(p.validate(), Err(ValidationError::BadMaxTokens));
        p.max_tokens = MAX_TOKENS_LIMIT;
        assert_eq!(p.validate(), Ok(()), "exact boundary is allowed");
        p.max_tokens = MAX_TOKENS_LIMIT + 1;
        assert_eq!(p.validate(), Err(ValidationError::BadMaxTokens));
        let mut p = payload("hi");
        p.temperature = 2.5;
        assert_eq!(p.validate(), Err(ValidationError::BadTemperature));
        let long = "x".repeat(MAX_PROMPT_CHARS + 1);
        assert_eq!(
            payload(&long).validate(),
            Err(ValidationError::PromptTooLong)
        );
    }

    #[test]
    fn payload_defaults_apply() {
        let p: JobPayload =
            serde_json::from_str(r#"{"messages":[{"role":"user","content":"hi"}]}"#).unwrap();
        assert_eq!((p.max_tokens, p.temperature, p.model), (128, 0.0, None));
    }
}
