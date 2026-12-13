"""ASGI middleware for request_id and correlation_id propagation."""

from __future__ import annotations

import re
import uuid
from typing import Any, Callable, MutableMapping

from fastapi import Request

from backend.logging_utils import reset_request_context, set_request_context


REQUEST_ID_HEADER = "X-Request-ID"
CORRELATION_ID_HEADER = "X-Correlation-ID"

_VALID_CORRELATION_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,128}$")


def generate_request_id() -> str:
    """Generate a unique per-request identifier."""
    return f"req-{uuid.uuid4().hex}"


def generate_correlation_id() -> str:
    """Generate a unique correlation identifier."""
    return f"corr-{uuid.uuid4().hex}"


def resolve_correlation_id(raw_value: str | None) -> str:
    """Accept a valid incoming correlation ID or generate a fresh one."""
    if raw_value is None:
        return generate_correlation_id()
    candidate = raw_value.strip()
    if _VALID_CORRELATION_ID_RE.fullmatch(candidate):
        return candidate
    return generate_correlation_id()


def get_request_identifiers(request: Request) -> tuple[str, str]:
    """Return (request_id, correlation_id) attached to the current request."""
    request_id = getattr(request.state, "request_id", None) or generate_request_id()
    correlation_id = (
        getattr(request.state, "correlation_id", None) or generate_correlation_id()
    )
    return request_id, correlation_id


class RequestContextMiddleware:
    """Pure ASGI middleware attaching request_id and correlation_id to every request."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(
        self,
        scope: MutableMapping[str, Any],
        receive: Callable[..., Any],
        send: Callable[..., Any],
    ) -> None:
        if scope.get("type") not in {"http", "websocket"}:
            await self.app(scope, receive, send)
            return

        headers = {
            key.decode("latin-1").lower(): val.decode("latin-1")
            for key, val in scope.get("headers", ())
        }
        request_id = generate_request_id()
        correlation_id = resolve_correlation_id(headers.get("x-correlation-id"))

        state = scope.setdefault("state", {})
        if isinstance(state, dict):
            state["request_id"] = request_id
            state["correlation_id"] = correlation_id

        tokens = set_request_context(request_id, correlation_id)

        async def send_with_identifiers(message: MutableMapping[str, Any]) -> None:
            if message.get("type") == "http.response.start":
                raw_headers = list(message.get("headers", ()))
                header_keys = {k.lower() for k, _ in raw_headers}
                if b"x-request-id" not in header_keys:
                    raw_headers.append((b"x-request-id", request_id.encode("latin-1")))
                if b"x-correlation-id" not in header_keys:
                    raw_headers.append(
                        (b"x-correlation-id", correlation_id.encode("latin-1"))
                    )
                message["headers"] = raw_headers
            await send(message)

        try:
            await self.app(scope, receive, send_with_identifiers)
        finally:
            reset_request_context(tokens)
