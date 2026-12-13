"""Local authorization boundary and sliding-window rate limiting."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone
import hmac
import re
from threading import RLock
from typing import Callable

from fastapi import Request

from backend.config import AppSettings
from backend.errors import BackendError, NormalizedErrorCode


Clock = Callable[[], datetime]
_VALID_PRINCIPAL_RE = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")


def _default_clock() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(frozen=True)
class AuthPrincipal:
    """Authenticated local principal attached to protected requests."""

    principal_id: str
    auth_mode: str


def authenticate_request(request: Request) -> AuthPrincipal:
    """Validate local development auth according to AppSettings."""
    settings: AppSettings = request.app.state.settings
    auth_header = request.headers.get("Authorization")
    dev_user_header = request.headers.get("X-Dev-User")

    if dev_user_header is not None:
        candidate = dev_user_header.strip()
        if not _VALID_PRINCIPAL_RE.fullmatch(candidate):
            raise BackendError(
                NormalizedErrorCode.INVALID_INPUT,
                "Invalid X-Dev-User header format.",
                retryable=False,
                status_code=400,
            )
    else:
        candidate = "local-dev"

    if settings.auth_mode == "mock_open":
        # In mock_open mode, missing Authorization defaults to local-dev,
        # while an explicitly malformed or wrong Bearer header still fails closed.
        if auth_header is not None:
            parts = auth_header.strip().split(" ", 1)
            if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
                raise BackendError(
                    NormalizedErrorCode.PERMISSION_DENIED,
                    "Malformed authorization credentials.",
                    retryable=False,
                    status_code=401,
                )
            if settings.local_auth_token is not None and not hmac.compare_digest(
                parts[1].strip(), settings.local_auth_token
            ):
                raise BackendError(
                    NormalizedErrorCode.PERMISSION_DENIED,
                    "Invalid authorization credentials.",
                    retryable=False,
                    status_code=401,
                )
        return AuthPrincipal(principal_id=candidate, auth_mode=settings.auth_mode)

    # bearer_token mode: strictly require matching Bearer token
    if not auth_header:
        raise BackendError(
            NormalizedErrorCode.PERMISSION_DENIED,
            "Authentication credentials are required.",
            retryable=False,
            status_code=401,
        )
    parts = auth_header.strip().split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
        raise BackendError(
            NormalizedErrorCode.PERMISSION_DENIED,
            "Malformed authorization credentials.",
            retryable=False,
            status_code=401,
        )
    expected_token = settings.local_auth_token or ""
    if not hmac.compare_digest(parts[1].strip(), expected_token):
        raise BackendError(
            NormalizedErrorCode.PERMISSION_DENIED,
            "Invalid authorization credentials.",
            retryable=False,
            status_code=401,
        )
    return AuthPrincipal(principal_id=candidate, auth_mode=settings.auth_mode)


def assert_session_owner(owner_id: str, principal: AuthPrincipal, session_id: str) -> None:
    """Enforce session ownership boundary for non-shared principals."""
    if owner_id != principal.principal_id:
        raise BackendError(
            NormalizedErrorCode.PERMISSION_DENIED,
            "You do not have permission to access this session.",
            retryable=False,
            status_code=403,
            details_redacted={"session_id": session_id},
        )


class InMemoryRateLimiter:
    """Thread-safe sliding-window rate limiter using an injectable UTC clock."""

    def __init__(self, clock: Clock | None = None, window_seconds: int = 60) -> None:
        self._lock = RLock()
        self._clock = clock or _default_clock
        self._window_seconds = window_seconds
        self._buckets: dict[tuple[str, str], deque[float]] = {}

    def check(self, bucket: str, subject: str, limit: int) -> None:
        """Record a request or raise 429 BackendError if limit is exceeded."""
        now_ts = self._clock().timestamp()
        cutoff = now_ts - self._window_seconds
        key = (bucket, subject)

        with self._lock:
            timestamps = self._buckets.setdefault(key, deque())
            while timestamps and timestamps[0] <= cutoff:
                timestamps.popleft()

            if len(timestamps) >= limit:
                retry_after = max(1, int(self._window_seconds - (now_ts - timestamps[0])))
                raise BackendError(
                    NormalizedErrorCode.PROVIDER_ERROR,
                    "Rate limit exceeded. Please wait briefly and retry.",
                    retryable=True,
                    status_code=429,
                    details_redacted={
                        "reason": "rate_limit_exceeded",
                        "bucket": bucket,
                        "retry_after_seconds": retry_after,
                    },
                )

            timestamps.append(now_ts)


def enforce_rate_limit(request: Request, bucket: str, principal: AuthPrincipal) -> None:
    """Apply configured rate limit for create or lifecycle operations."""
    settings: AppSettings = request.app.state.settings
    if not settings.rate_limit_enabled:
        return
    limiter: InMemoryRateLimiter = request.app.state.rate_limiter
    client_host = request.client.host if request.client else "unknown"
    subject = f"{principal.principal_id}:{client_host}"
    limit = (
        settings.rate_limit_create_per_minute
        if bucket == "create"
        else settings.rate_limit_lifecycle_per_minute
    )
    limiter.check(bucket, subject, limit)
