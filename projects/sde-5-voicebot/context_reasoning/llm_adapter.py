"""LLM adapter with explicit external opt-in and strict privacy/result checks."""

import json
import logging
import math
from typing import Protocol

from pydantic import ValidationError

from .latency import measure_latency
from .mock_reasoning import run_mock_reasoning
from .privacy import redact_reasoning_request, redact_sensitive_text
from .schemas import ReasoningRequest, ReasoningResult
from .session import ConsentRevokedError, ContextSession, ReasoningLease
from .validation import validate_request, validate_result


_LOGGER = logging.getLogger(__name__)


class LLMAdapterError(RuntimeError):
    """Raised when a client fails or returns invalid structured output."""


class LLMClient(Protocol):
    """Interface for clients that return structured reasoning output.

    Implementations must honor ``timeout_seconds`` for their own I/O operation.
    """

    def generate(
        self,
        request: ReasoningRequest,
        timeout_seconds: float,
    ) -> str | dict[str, object]:
        """Return a JSON object or its JSON-encoded representation."""


class MockLLMClient:
    """Adapt the existing deterministic mock reasoning function to this interface."""

    def generate(
        self,
        request: ReasoningRequest,
        timeout_seconds: float,
    ) -> dict[str, object]:
        """Return a structured result without network access or credentials."""
        del timeout_seconds
        return run_mock_reasoning(request).model_dump(mode="json")


class LLMAdapter:
    """Call an LLM client and validate its output as a grounded mock result."""

    def __init__(
        self,
        client: LLMClient | None = None,
        timeout_seconds: float = 5.0,
        max_retries: int = 2,
        external_processing_enabled: bool = False,
    ) -> None:
        if (
            not isinstance(timeout_seconds, (int, float))
            or isinstance(timeout_seconds, bool)
            or not math.isfinite(timeout_seconds)
            or timeout_seconds <= 0
        ):
            raise ValueError("Timeout must be a positive finite number.")
        if (
            not isinstance(max_retries, int)
            or isinstance(max_retries, bool)
            or max_retries < 0
        ):
            raise ValueError("Maximum retries must be a non-negative integer.")
        if not isinstance(external_processing_enabled, bool):
            raise ValueError("External processing configuration must be a boolean.")
        if (
            client is not None
            and type(client) is not MockLLMClient
            and not external_processing_enabled
        ):
            raise ValueError(
                "Custom LLM clients require external_processing_enabled=True."
            )

        self.client = client if client is not None else MockLLMClient()
        self.timeout_seconds = float(timeout_seconds)
        self.max_retries = max_retries

    @measure_latency("llm_completion")
    def complete(
        self,
        request: ReasoningRequest,
        session: ContextSession | None = None,
    ) -> ReasoningResult:
        """Return a schema-validated result, retrying only transient failures."""
        source_context = request.context
        bound_session = source_context._consent_session
        if session is None and isinstance(bound_session, ContextSession):
            session = bound_session
        elif session is not None and bound_session not in (None, session):
            raise ConsentRevokedError(
                "Reasoning context belongs to a different consent session."
            )
        request = redact_reasoning_request(request)
        validate_request(request)
        lease = (
            session.begin_reasoning(source_context, request)
            if session is not None
            else None
        )
        try:
            result = self._complete_request(request, session, lease)
            if session is not None and lease is not None:
                session.complete_reasoning(lease)
            return result
        finally:
            if session is not None and lease is not None:
                session.end_reasoning(lease)

    def _complete_request(
        self,
        request: ReasoningRequest,
        session: ContextSession | None,
        lease: ReasoningLease | None,
    ) -> ReasoningResult:
        output: str | dict[str, object] | None = None

        _LOGGER.info("LLM completion started; sensitive input redacted")
        for attempt in range(self.max_retries + 1):
            if session is not None and lease is not None:
                session.assert_reasoning_active(lease)
            try:
                output = self.client.generate(
                    request,
                    timeout_seconds=self.timeout_seconds,
                )
            except ConsentRevokedError:
                raise
            except (TimeoutError, ConnectionError) as error:
                if session is not None and lease is not None:
                    session.assert_reasoning_active(lease)
                _LOGGER.warning(
                    "LLM client transient failure (type=%s)",
                    type(error).__name__,
                )
                if attempt == self.max_retries:
                    raise LLMAdapterError(
                        "LLM client failed after the configured retries."
                    ) from None
            except Exception as error:
                if session is not None and lease is not None:
                    session.assert_reasoning_active(lease)
                _LOGGER.error(
                    "LLM client failed (type=%s)",
                    type(error).__name__,
                )
                raise LLMAdapterError("LLM client failed.") from None
            else:
                if session is not None and lease is not None:
                    session.assert_reasoning_active(lease)
                break

        try:
            payload = self._parse_output(output)
        except LLMAdapterError:
            _LOGGER.warning("LLM client returned malformed output")
            raise
        try:
            result = ReasoningResult.model_validate(payload)
            result = validate_result(request, result)
        except (ValidationError, ValueError, TypeError):
            _LOGGER.warning("LLM client returned invalid or unsafe output")
            raise LLMAdapterError(
                "LLM client returned invalid or unsafe output."
            ) from None

        if session is not None and lease is not None:
            session.assert_reasoning_active(lease)
        _LOGGER.info("LLM completion completed")
        return result.model_copy(
            update={"answer": redact_sensitive_text(result.answer)}
        )

    @staticmethod
    def _parse_output(
        output: str | dict[str, object] | None,
    ) -> dict[str, object]:
        if isinstance(output, str):
            try:
                output = json.loads(output)
            except json.JSONDecodeError:
                raise LLMAdapterError(
                    "LLM client returned malformed JSON."
                ) from None

        if not isinstance(output, dict):
            raise LLMAdapterError("LLM client output must be a JSON object.")
        return output