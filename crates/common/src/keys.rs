//! Redis key names and TTLs from ARCHITECTURE section 2.2.

pub const STREAM: &str = "jobs";
pub const DLQ_STREAM: &str = "jobs:dlq";
pub const GROUP: &str = "workers";

pub const JOB_TTL_SECS: u64 = 24 * 3600;
pub const IDEM_TTL_SECS: u64 = 24 * 3600;
pub const WORKER_TTL_SECS: u64 = 3600;

pub fn job(id: &str) -> String {
    format!("job:{id}")
}

pub fn idem(key: &str) -> String {
    format!("idem:{key}")
}

pub fn worker(id: &str) -> String {
    format!("worker:{id}")
}

#[cfg(test)]
mod tests {
    #[test]
    fn key_formats_match_spec() {
        assert_eq!(super::job("abc"), "job:abc");
        assert_eq!(super::idem("k1"), "idem:k1");
        assert_eq!(super::worker("w1"), "worker:w1");
    }
}
