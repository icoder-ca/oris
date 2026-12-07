"""One error shape for every HTTP response: {"error": {"code", "message"}}."""

from __future__ import annotations

from typing import Optional


class ApiError(Exception):
    def __init__(
        self, status: int, code: str, message: str, headers: Optional[dict[str, str]] = None
    ) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.headers = headers


def error_body(code: str, message: str) -> dict:
    return {"error": {"code": code, "message": message}}


def bad_request(message: str, code: str = "bad_request") -> ApiError:
    return ApiError(400, code, message)


def unauthorized(message: str = "Missing or invalid access token.") -> ApiError:
    return ApiError(401, "unauthorized", message, {"WWW-Authenticate": "Bearer"})


def forbidden(message: str, code: str = "forbidden") -> ApiError:
    return ApiError(403, code, message)


def premium_required(message: str = "This needs a paid plan.") -> ApiError:
    return ApiError(402, "premium_required", message)


def not_found(message: str = "Not found.", code: str = "not_found") -> ApiError:
    return ApiError(404, code, message)


def conflict(message: str, code: str = "conflict") -> ApiError:
    return ApiError(409, code, message)


def too_large(message: str = "Request body is too large.") -> ApiError:
    return ApiError(413, "too_large", message)


def rate_limited(message: str = "Too many requests. Try again later.", retry_after: int = 60) -> ApiError:
    return ApiError(429, "rate_limited", message, {"Retry-After": str(retry_after)})


def unavailable(message: str, code: str = "unavailable") -> ApiError:
    return ApiError(503, code, message)
