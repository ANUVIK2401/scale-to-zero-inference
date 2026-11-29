//! Shared job types, Redis keys, state machine, Lua scripts and config.

/// Crate version, shared by the gateway and worker banners.
pub const VERSION: &str = env!("CARGO_PKG_VERSION");
