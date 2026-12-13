"""Standardized W5 error envelope, domain error mapping, and FastAPI handlers."""

from __future__ import annotations

from enum import Enum
import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException

from audio.device import DeviceError
from audio.schemas import AudioError
from backend.logging_utils import redact_details
from backend.middleware import (
    CORRELATION_ID_HEADER,
    REQUEST_ID_HEADER,
    get_request_identifiers,
)
from speech_to_text.error_handler import SpeechToTextError


_LOGGER = logging.getLogger("voicebot.backend")


class NormalizedErrorCode(str, Enum):
    """Canonical error codes aligned with W6 frontend SafeError."""

    TIMEOUT = "TIMEOUT"
    INVALID_INPUT = "INVALID_INPUT"
    PROVIDER_ERROR = "PROVIDER_ERROR"
    INTERNAL_ERROR = "INTERNAL_ERROR"
    CONNECTION_LOST = "CONNECTION_LOST"
    PERMISSION_DENIED = "PERMISSION_DENIED"
    OFFLINE = "OFFLINE"
    UNSUPPORTED_BACKEND = "UNSUPPORTED_BACKEND"


_SAFE_DEFAULT_MESSAGES: dict[NormalizedErrorCode, str] = {
    NormalizedErrorCode.TIMEOUT: "The request timed out. You can safely retry.",
    NormalizedErrorCode.INVALID_INPUT: "The request input is invalid or malformed.",
    NormalizedErrorCode.PROVIDER_ERROR: "A downstream service encountered a temporary error. Please retry.",
    NormalizedErrorCode.INTERNAL_ERROR: "An unexpected internal error occurred. Please try again.",
    NormalizedErrorCode.CONNECTION_LOST: "The session stream connection was interrupted.",
    NormalizedErrorCode.PERMISSION_DENIED: "Permission is required before performing this action.",
    NormalizedErrorCode.OFFLINE: "Service is currently offline.",
    NormalizedErrorCode.UNSUPPORTED_BACKEND: "Requested backend capability is not configured.",
}


class ErrorEnvelope(BaseModel):
    """W5 error response compatible with W6 SafeError (code, message, retryable)."""

    model_config = ConfigDict(extra="forbid")

    code: NormalizedErrorCode
    message: str
    message_safe_for_user: str
    retryable: bool
    correlation_id: str
    request_id: str
    details_redacted: dict[str, Any] = Field(default_factory=dict)


class BackendError(Exception):
    """Base typed backend exception producing a safe HTTP error envelope."""

    def __init__(
        self,
        code: NormalizedErrorCode,
        message_safe_for_user: str | None = None,
        *,
        retryable: bool = False,
        status_code: int = 400,
        details_redacted: dict[str, Any] | None = None,
    ) -> None:
        safe_message = message_safe_for_user or _SAFE_DEFAULT_MESSAGES[code]
        super().__init__(safe_message)
        self.code = code
        self.message_safe_for_user = safe_message
        self.retryable = retryable
        self.status_code = status_code
        sanitized = redact_details(details_redacted or {})
        self.details_redacted = sanitized if isinstance(sanitized, dict) else {}


_STT_CODE_MAP: dict[str, tuple[NormalizedErrorCode, int]] = {
    "TIMEOUT": (NormalizedErrorCode.TIMEOUT, 504),
    "INVALID_INPUT": (NormalizedErrorCode.INVALID_INPUT, 400),
    "PROVIDER_ERROR": (NormalizedErrorCode.PROVIDER_ERROR, 502),
    "INTERNAL_ERROR": (NormalizedErrorCode.INTERNAL_ERROR, 500),
}

_WORKFLOW_CODE_MAP: dict[str, tuple[NormalizedErrorCode, int, bool]] = {
    "APPROVAL_EXPIRED": (NormalizedErrorCode.TIMEOUT, 409, False),
    "VALIDATION_ERROR": (NormalizedErrorCode.INVALID_INPUT, 400, False),
    "ILLEGAL_STATE_TRANSITION": (NormalizedErrorCode.INVALID_INPUT, 409, False),
    "POLICY_VIOLATION": (NormalizedErrorCode.PERMISSION_DENIED, 403, False),
    "APPROVAL_REJECTED": (NormalizedErrorCode.PERMISSION_DENIED, 403, False),
    "APPROVAL_PENDING": (NormalizedErrorCode.INVALID_INPUT, 409, False),
    "DUPLICATE_APPROVAL_DECISION": (NormalizedErrorCode.INVALID_INPUT, 409, False),
    "DUPLICATE_WORKFLOW": (NormalizedErrorCode.INVALID_INPUT, 409, False),
    "IDEMPOTENCY_VIOLATION": (NormalizedErrorCode.INVALID_INPUT, 409, False),
    "UNKNOWN_WORKFLOW": (NormalizedErrorCode.INVALID_INPUT, 404, False),
    "EXECUTION_ERROR": (NormalizedErrorCode.PROVIDER_ERROR, 502, True),
}


def map_domain_error(exc: Exception) -> BackendError:
    """Safely translate W1/W2/W3/W4 domain exceptions into a BackendError."""
    if isinstance(exc, BackendError):
        return exc

    if isinstance(exc, DeviceError):
        lowered = str(exc).lower()
        if "permission" in lowered or "denied" in lowered:
            return BackendError(
                NormalizedErrorCode.PERMISSION_DENIED,
                "Microphone permission is required for the selected audio device.",
                retryable=False,
                status_code=403,
                details_redacted={"domain": "audio"},
            )
        return BackendError(
            NormalizedErrorCode.INVALID_INPUT,
            "The requested audio device configuration is invalid.",
            retryable=False,
            status_code=400,
            details_redacted={"domain": "audio"},
        )

    if isinstance(exc, AudioError):
        return BackendError(
            NormalizedErrorCode.INVALID_INPUT,
            "Invalid audio input or audio lifecycle operation.",
            retryable=False,
            status_code=400,
            details_redacted={"domain": "audio"},
        )

    if isinstance(exc, SpeechToTextError):
        mapped_code, status_code = _STT_CODE_MAP.get(
            exc.error_code, (NormalizedErrorCode.PROVIDER_ERROR, 502)
        )
        return BackendError(
            mapped_code,
            _SAFE_DEFAULT_MESSAGES[mapped_code],
            retryable=bool(exc.retryable),
            status_code=status_code,
            details_redacted={"domain": "speech_to_text"},
        )

    # Structural mapping for W3/W4 errors without importing unmerged packages.
    exc_name = type(exc).__name__
    if exc_name == "ConsentRevokedError":
        return BackendError(
            NormalizedErrorCode.PERMISSION_DENIED,
            "Action blocked because capture consent is inactive or revoked.",
            retryable=False,
            status_code=403,
            details_redacted={"domain": "context_reasoning"},
        )
    if exc_name in {"CaptureError", "ProposalValidationError"}:
        return BackendError(
            NormalizedErrorCode.INVALID_INPUT,
            _SAFE_DEFAULT_MESSAGES[NormalizedErrorCode.INVALID_INPUT],
            retryable=False,
            status_code=400,
            details_redacted={"domain": "context_reasoning"},
        )
    if exc_name == "ApprovalGateError":
        return BackendError(
            NormalizedErrorCode.PERMISSION_DENIED,
            "Action blocked by approval gate or consent state.",
            retryable=False,
            status_code=403,
            details_redacted={"domain": "context_reasoning"},
        )
    if exc_name == "LLMAdapterError":
        return BackendError(
            NormalizedErrorCode.PROVIDER_ERROR,
            _SAFE_DEFAULT_MESSAGES[NormalizedErrorCode.PROVIDER_ERROR],
            retryable=True,
            status_code=502,
            details_redacted={"domain": "context_reasoning"},
        )

    domain_code = getattr(exc, "error_code", None)
    if isinstance(domain_code, str) and domain_code in _WORKFLOW_CODE_MAP:
        norm_code, status_code, retryable = _WORKFLOW_CODE_MAP[domain_code]
        return BackendError(
            norm_code,
            _SAFE_DEFAULT_MESSAGES[norm_code],
            retryable=retryable,
            status_code=status_code,
            details_redacted={"domain": "workflow", "domain_code": domain_code},
        )

    if isinstance(exc, TimeoutError):
        return BackendError(
            NormalizedErrorCode.TIMEOUT,
            _SAFE_DEFAULT_MESSAGES[NormalizedErrorCode.TIMEOUT],
            retryable=True,
            status_code=504,
        )

    return BackendError(
        NormalizedErrorCode.INTERNAL_ERROR,
        _SAFE_DEFAULT_MESSAGES[NormalizedErrorCode.INTERNAL_ERROR],
        retryable=False,
        status_code=500,
    )


def build_error_response(
    request: Request,
    *,
    code: NormalizedErrorCode,
    message_safe_for_user: str,
    retryable: bool,
    status_code: int,
    details_redacted: dict[str, Any] | None = None,
) -> JSONResponse:
    """Create a JSONResponse containing the standardized ErrorEnvelope and ID headers."""
    request_id, correlation_id = get_request_identifiers(request)
    sanitized_details = redact_details(details_redacted or {})
    envelope = ErrorEnvelope(
        code=code,
        message=message_safe_for_user,
        message_safe_for_user=message_safe_for_user,
        retryable=retryable,
        correlation_id=correlation_id,
        request_id=request_id,
        details_redacted=sanitized_details if isinstance(sanitized_details, dict) else {},
    )
    return JSONResponse(
        status_code=status_code,
        content=envelope.model_dump(mode="json"),
        headers={
            REQUEST_ID_HEADER: request_id,
            CORRELATION_ID_HEADER: correlation_id,
        },
    )


def _validation_field_summary(exc: RequestValidationError | ValidationError) -> list[str]:
    fields: list[str] = []
    for err in exc.errors():
        loc = ".".join(str(part) for part in err.get("loc", ()))
        if loc and loc not in fields:
            fields.append(loc)
    return fields


def register_exception_handlers(app: FastAPI) -> None:
    """Register global FastAPI exception handlers returning ErrorEnvelope."""

    @app.exception_handler(BackendError)
    async def handle_backend_error(request: Request, exc: BackendError) -> JSONResponse:
        _LOGGER.warning(
            "Handled backend error",
            extra={"extra_data": {"code": exc.code.value, "status_code": exc.status_code}},
        )
        response = build_error_response(
            request,
            code=exc.code,
            message_safe_for_user=exc.message_safe_for_user,
            retryable=exc.retryable,
            status_code=exc.status_code,
            details_redacted=exc.details_redacted,
        )
        if exc.status_code == 429 and "retry_after_seconds" in exc.details_redacted:
            response.headers["Retry-After"] = str(exc.details_redacted["retry_after_seconds"])
        return response

    @app.exception_handler(RequestValidationError)
    async def handle_request_validation_error(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        fields = _validation_field_summary(exc)
        _LOGGER.warning(
            "Request validation failed",
            extra={"extra_data": {"fields": fields}},
        )
        return build_error_response(
            request,
            code=NormalizedErrorCode.INVALID_INPUT,
            message_safe_for_user="The request payload or parameters failed validation.",
            retryable=False,
            status_code=422,
            details_redacted={"invalid_fields": fields},
        )

    @app.exception_handler(ValidationError)
    async def handle_pydantic_validation_error(
        request: Request, exc: ValidationError
    ) -> JSONResponse:
        fields = _validation_field_summary(exc)
        _LOGGER.warning(
            "Schema validation failed",
            extra={"extra_data": {"fields": fields}},
        )
        return build_error_response(
            request,
            code=NormalizedErrorCode.INVALID_INPUT,
            message_safe_for_user="Schema validation failed for the supplied input.",
            retryable=False,
            status_code=422,
            details_redacted={"invalid_fields": fields},
        )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(
        request: Request, exc: StarletteHTTPException
    ) -> JSONResponse:
        status = exc.status_code
        if status in {401, 403}:
            code = NormalizedErrorCode.PERMISSION_DENIED
            retryable = False
        elif status in {408, 504}:
            code = NormalizedErrorCode.TIMEOUT
            retryable = True
        elif status == 501:
            code = NormalizedErrorCode.UNSUPPORTED_BACKEND
            retryable = False
        elif status in {502, 503}:
            code = NormalizedErrorCode.PROVIDER_ERROR
            retryable = True
        elif 400 <= status < 500:
            code = NormalizedErrorCode.INVALID_INPUT
            retryable = False
        else:
            code = NormalizedErrorCode.INTERNAL_ERROR
            retryable = False

        _LOGGER.warning(
            "HTTP exception handled",
            extra={"extra_data": {"status_code": status, "code": code.value}},
        )
        return build_error_response(
            request,
            code=code,
            message_safe_for_user=_SAFE_DEFAULT_MESSAGES[code],
            retryable=retryable,
            status_code=status,
            details_redacted={"http_status": status},
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        mapped = map_domain_error(exc)
        if mapped.code is NormalizedErrorCode.INTERNAL_ERROR:
            _LOGGER.error(
                "Unhandled exception caught by API boundary",
                extra={"extra_data": {"exception_type": type(exc).__name__}},
            )
        else:
            _LOGGER.warning(
                "Domain exception mapped by API boundary",
                extra={
                    "extra_data": {
                        "exception_type": type(exc).__name__,
                        "code": mapped.code.value,
                    }
                },
            )
        return build_error_response(
            request,
            code=mapped.code,
            message_safe_for_user=mapped.message_safe_for_user,
            retryable=mapped.retryable,
            status_code=mapped.status_code,
            details_redacted=mapped.details_redacted,
        )
