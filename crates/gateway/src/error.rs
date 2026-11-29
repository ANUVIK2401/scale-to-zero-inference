//! API error type mapped to HTTP responses.

use axum::http::{header, StatusCode};
use axum::response::{IntoResponse, Response};
use axum::Json;
use serde_json::json;

#[derive(Debug, thiserror::Error)]
pub enum ApiError {
    #[error("{0}")]
    BadRequest(String),
    #[error("job not found")]
    NotFound,
    #[error("queue full")]
    QueueFull { retry_after_secs: u64 },
    #[error("job {status}: {detail}")]
    JobFailed { status: String, detail: String },
    #[error("redis: {0}")]
    Redis(#[from] redis::RedisError),
}

impl IntoResponse for ApiError {
    fn into_response(self) -> Response {
        let msg = self.to_string();
        match self {
            Self::BadRequest(_) => {
                (StatusCode::BAD_REQUEST, Json(json!({ "error": msg }))).into_response()
            }
            Self::NotFound => {
                (StatusCode::NOT_FOUND, Json(json!({ "error": msg }))).into_response()
            }
            Self::QueueFull { retry_after_secs } => (
                StatusCode::TOO_MANY_REQUESTS,
                [(header::RETRY_AFTER, retry_after_secs.to_string())],
                Json(json!({ "error": msg })),
            )
                .into_response(),
            Self::JobFailed { .. } => {
                (StatusCode::BAD_GATEWAY, Json(json!({ "error": msg }))).into_response()
            }
            Self::Redis(e) => {
                tracing::error!(error = %e, "redis error");
                (
                    StatusCode::SERVICE_UNAVAILABLE,
                    Json(json!({ "error": "backend store unavailable" })),
                )
                    .into_response()
            }
        }
    }
}
