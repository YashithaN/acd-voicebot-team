"""Redact common sensitive values from text before it is handled downstream."""

import re

from .schemas import ContextItem, ReasoningRequest, ScreenContext


_ASSIGNED_CREDENTIAL = re.compile(
    r"(?i)(\b(?:api[_-]?key|access[_-]?(?:key|token)|refresh[_-]?token|"
    r"auth[_-]?token|client[_-]?secret|secret|password|passwd|token)\b"
    r"\s*[:=]\s*)(?:\"[^\"]*\"|'[^']*'|[^\s,;]+)"
)
_BEARER_TOKEN = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/-]+=*")
_COMMON_API_KEY = re.compile(
    r"(?i)\b(?:"
    r"sk-[A-Za-z0-9_-]{16,}|"
    r"AIza[A-Za-z0-9_-]{30,}|"
    r"AKIA[0-9A-Z]{16}|"
    r"gh[pousr]_[A-Za-z0-9_]{20,}|"
    r"github_pat_[A-Za-z0-9_]{20,}|"
    r"xox[baprs]-[A-Za-z0-9-]{10,}"
    r")\b"
)
_JWT = re.compile(
    r"\beyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\b"
)
_EMAIL = re.compile(
    r"(?<![\w.+-])[A-Z0-9.!#$%&'*+/=?^_`{|}~-]+@"
    r"(?:[A-Z0-9](?:[A-Z0-9-]{0,61}[A-Z0-9])?\.)+[A-Z]{2,63}\b",
    re.IGNORECASE,
)
_US_PHONE = re.compile(
    r"(?<!\w)(?:\+?1[\s.-]?)?(?:\(\d{3}\)|\d{3})"
    r"[\s.-]?\d{3}[\s.-]?\d{4}(?!\w)"
)

_REDACTED = "[REDACTED]"


def redact_sensitive_text(text: str) -> str:
    """Replace common credentials and personal contact details in ``text``."""
    redacted = _ASSIGNED_CREDENTIAL.sub(rf"\1{_REDACTED}", text)
    redacted = _BEARER_TOKEN.sub(f"Bearer {_REDACTED}", redacted)
    redacted = _COMMON_API_KEY.sub(_REDACTED, redacted)
    redacted = _JWT.sub(_REDACTED, redacted)
    redacted = _EMAIL.sub(_REDACTED, redacted)
    return _US_PHONE.sub(_REDACTED, redacted)


def redact_context_item(item: ContextItem) -> ContextItem:
    """Return a context item with text redacted and metadata relationships kept."""
    data = item.model_dump(mode="python")
    data["item_id"] = redact_sensitive_text(item.item_id)
    data["content"] = redact_sensitive_text(item.content)
    data["source"]["source_id"] = redact_sensitive_text(item.source.source_id)
    return ContextItem.model_validate(data)


def redact_screen_context(context: ScreenContext) -> ScreenContext:
    """Return a validated context with sensitive text and identifiers redacted."""
    data = context.model_dump(mode="python")
    data["context_id"] = redact_sensitive_text(context.context_id)
    data["frame_id"] = redact_sensitive_text(context.frame_id)
    data["items"] = [
        redact_context_item(item).model_dump(mode="python")
        for item in context.items
    ]
    return ScreenContext.model_validate(data)


def redact_reasoning_request(request: ReasoningRequest) -> ReasoningRequest:
    """Return a request with its question and context text redacted."""
    data = request.model_dump(mode="python")
    data["request_id"] = redact_sensitive_text(request.request_id)
    data["question"] = redact_sensitive_text(request.question)
    data["context"] = redact_screen_context(request.context).model_dump(mode="python")
    return ReasoningRequest.model_validate(data)
