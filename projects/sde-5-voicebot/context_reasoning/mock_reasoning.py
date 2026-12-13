"""Deterministic mock reasoning for W3."""

from .latency import measure_latency
from .schemas import ReasoningRequest, ReasoningResult
from .privacy import redact_reasoning_request
from .reasoning_rules import (
    expected_mock_answer,
    is_injection_clause as _is_injection_clause,
    sanitize_untrusted_text,
)
from .session import ContextSession, ReasoningLease
from .validation import validate_request, validate_result


@measure_latency("mock_reasoning")
def run_mock_reasoning(
    request: ReasoningRequest,
    session: ContextSession | None = None,
) -> ReasoningResult:
    """Return a deterministic answer using only the strongest matching context."""

    source_context = request.context
    bound_session = source_context._consent_session
    if session is None and isinstance(bound_session, ContextSession):
        session = bound_session
    elif session is not None and bound_session not in (None, session):
        raise ValueError("Reasoning context belongs to a different consent session.")
    request = redact_reasoning_request(request)
    validate_request(request)
    lease = (
        session.begin_reasoning(source_context, request)
        if session is not None
        else None
    )

    try:
        if session is not None and lease is not None:
            session.assert_reasoning_active(lease)

        answer, grounded_item_ids = expected_mock_answer(request)
        confidence = 0.9 if grounded_item_ids else 0.0

        result = ReasoningResult(
            request_id=request.request_id,
            answer=answer,
            grounded_item_ids=grounded_item_ids,
            confidence=confidence,
            prompt_version=request.prompt_version,
            mode="mock",
        )
        result = validate_result(request, result)
        if session is not None and lease is not None:
            session.complete_reasoning(lease)
        return result
    finally:
        if session is not None and lease is not None:
            session.end_reasoning(lease)