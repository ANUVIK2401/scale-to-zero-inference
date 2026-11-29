//! Shared job types, Redis keys, state machine, Lua scripts and config.

pub mod config;
pub mod job;
pub mod keys;
pub mod redis_ops;
pub mod test_redis;

pub use config::{ConfigError, GatewayConfig};
pub use job::{now_ms, Job, JobPayload, JobStatus, Message, Timings, ValidationError};

/// Crate version, shared by the gateway and worker banners.
pub const VERSION: &str = env!("CARGO_PKG_VERSION");
