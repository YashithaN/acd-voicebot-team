"""Structured JSON logging with request/correlation ID propagation and redaction."""

from __future__ import annotations

from contextvars import ContextVar, Token
from datetime import datetime, timezone
import json
import logging
import re
from typing import Any


_request_id_var: ContextVar[str | None] = ContextVar("voicebot_request_id", default=None)
_correlation_id_var: ContextVar[str | None] = ContextVar(
    "voicebot_correlation_id", default=None
)

_SENSITIVE_KEYS = frozenset(
    {
        "api_key",
        "apikey",
        "access_token",
        "refresh_token",
        "auth_token",
        "authorization",
        "client_secret",
        "secret",
        "password",
        "passwd",
        "token",
        "local_auth_token",
        "audio_data",
        "raw_audio",
        "audio_base64",
        "audio_bytes",
        "transcript",
        "text",
        "question",
        "answer",
        "summary",
        "email",
        "phone",
    }
)

_ASSIGNED_SECRET_RE = re.compile(
    r"(?i)(\b(?:api[_-]?key|access[_-]?token|refresh[_-]?token|auth[_-]?token|"
    r"client[_-]?secret|secret|password|passwd|token)\b\s*[:=]\s*)"
    r"(?:\"[^\"]*\"|'[^']*'|[^\s,;]+)"
)
_BEARER_RE = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/-]+=*")
_API_KEY_RE = re.compile(
    r"(?i)\b(?:sk-[A-Za-z0-9_-]{16,}|AIza[A-Za-z0-9_-]{30,}|"
    r"AKIA[0-9A-Z]{16}|gh[pousr]_[A-Za-z0-9_]{20,})\b"
)
_JWT_RE = re.compile(r"\beyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\b")
_EMAIL_RE = re.compile(
    r"(?<![\w.+-])[A-Z0-9.!#$%&'*+/=?^_`{|}~-]+@"
    r"(?:[A-Z0-9](?:[A-Z0-9-]{0,61}[A-Z0-9])?\.)+[A-Z]{2,63}\b",
    re.IGNORECASE,
)

_REDACTED = "[REDACTED]"


def get_request_id() -> str | None:
    """Return the active request ID from the current execution context."""
    return _request_id_var.get()


def get_correlation_id() -> str | None:
    """Return the active correlation ID from the current execution context."""
    return _correlation_id_var.get()


def set_request_context(
    request_id: str, correlation_id: str
) -> tuple[Token[str | None], Token[str | None]]:
    """Bind request_id and correlation_id into ContextVars."""
    return (
        _request_id_var.set(request_id),
        _correlation_id_var.set(correlation_id),
    )


def reset_request_context(
    tokens: tuple[Token[str | None], Token[str | None]],
) -> None:
    """Restore previous request_id and correlation_id ContextVars."""
    req_token, corr_token = tokens
    _request_id_var.reset(req_token)
    _correlation_id_var.reset(corr_token)


def redact_text(value: str) -> str:
    """Redact common credentials, tokens, and email addresses from text."""
    redacted = _ASSIGNED_SECRET_RE.sub(rf"\1{_REDACTED}", value)
    redacted = _BEARER_RE.sub(f"Bearer {_REDACTED}", redacted)
    redacted = _API_KEY_RE.sub(_REDACTED, redacted)
    redacted = _JWT_RE.sub(_REDACTED, redacted)
    return _EMAIL_RE.sub(_REDACTED, redacted)


def redact_details(value: Any) -> Any:
    """Recursively sanitize structured payloads before logging or error emission."""
    if isinstance(value, dict):
        sanitized: dict[str, Any] = {}
        for raw_key, item in value.items():
            key = str(raw_key)
            if key.lower() in _SENSITIVE_KEYS:
                sanitized[key] = _REDACTED
            else:
                sanitized[key] = redact_details(item)
        return sanitized
    if isinstance(value, (list, tuple)):
        return [redact_details(item) for item in value]
    if isinstance(value, bytes):
        return f"<bytes:{len(value)}>"
    if isinstance(value, str):
        return redact_text(value)
    return value


class JsonLogFormatter(logging.Formatter):
    """Formats log records as single-line redacted JSON with correlation IDs."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": redact_text(record.getMessage()),
            "request_id": getattr(record, "request_id", None) or get_request_id(),
            "correlation_id": getattr(record, "correlation_id", None)
            or get_correlation_id(),
        }
        extra_data = getattr(record, "extra_data", None)
        if isinstance(extra_data, dict) and extra_data:
            payload["details"] = redact_details(extra_data)
        return json.dumps(payload, separators=(",", ":"), default=str)


def configure_logging(level: str = "INFO") -> logging.Logger:
    """Configure and return the structured backend logger."""
    logger = logging.getLogger("voicebot.backend")
    logger.setLevel(getattr(logging, level.upper(), logging.INFO))
    logger.propagate = False

    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(JsonLogFormatter())
        logger.addHandler(handler)
    else:
        for handler in logger.handlers:
            handler.setFormatter(JsonLogFormatter())

    return logger
