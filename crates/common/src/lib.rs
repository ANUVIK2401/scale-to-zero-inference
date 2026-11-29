//! Shared job types, Redis keys, state machine, Lua scripts and config.

pub mod job;

pub use job::{now_ms, Job, JobPayload, JobStatus, Message, Timings, ValidationError};

/// Crate version, shared by the gateway and worker banners.
pub const VERSION: &str = env!("CARGO_PKG_VERSION");
