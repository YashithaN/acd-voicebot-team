
"""Validation helpers for W3 context, reasoning, and workflow proposals."""

from .latency import measure_latency
from .reasoning_rules import expected_mock_answer
from .schemas import (
    ReasoningRequest,
    ReasoningResult,
    ScreenContext,
    WorkflowProposal,
)
from .session import ConsentRevokedError, ContextSession


def is_context_valid(context: ScreenContext) -> bool:
    """Return True if the ScreenContext has not been invalidated by consent withdrawal."""
    if getattr(context, "_invalidated", False):
        return False
    session = getattr(context, "_consent_session", None)
    if session is not None:
        if isinstance(session, ContextSession):
            try:
                session.context_generation(context)
                return True
            except ConsentRevokedError:
                return False
        if hasattr(session, "is_context_active"):
            return bool(session.is_context_active(context))
    return True


def assert_context_valid(context: ScreenContext) -> ScreenContext:
    """Ensure a ScreenContext has not been invalidated by consent withdrawal."""
    if not is_context_valid(context):
        if isinstance(getattr(context, "_consent_session", None), ContextSession):
            raise ConsentRevokedError(
                "Context is not active in this consent session."
            )
        raise ValueError(
            "Screen context is invalid because capture consent was withdrawn."
        )
    return context


def validate_request(request: ReasoningRequest) -> ReasoningRequest:
    """Validate a reasoning request and return it."""
    if not request.question.strip():
        raise ValueError("Request question must not be empty.")

    if request.context.capture_enabled is not False:
        raise ValueError("Real screen capture must remain disabled.")

    assert_context_valid(request.context)
    return request


@measure_latency("result_validation")
def validate_result(
    request: ReasoningRequest,
    result: ReasoningResult,
) -> ReasoningResult:
    """Ensure a result matches its request, respects grounding, and remains consented."""
    if result.request_id != request.request_id:
        raise ValueError("Result request_id does not match the request.")

    if result.prompt_version != request.prompt_version:
        raise ValueError("Result prompt_version does not match the request.")

    available_ids = {item.item_id for item in request.context.items}
    unknown_ids = set(result.grounded_item_ids) - available_ids

    if unknown_ids:
        raise ValueError(
            f"Result references unknown context item IDs: {sorted(unknown_ids)}"
        )

    if result.mode != "mock":
        raise ValueError("W3 reasoning must use mock mode.")

    if not result.grounded_item_ids:
        if result.confidence > 0.0:
            raise ValueError(
                "Result without grounded_item_ids must have confidence 0.0."
            )
        lowered_answer = result.answer.casefold()
        if (
            "insufficient evidence" not in lowered_answer
            and "no supporting evidence" not in lowered_answer
        ):
            raise ValueError(
                "Result without grounded_item_ids must return an explicit no-evidence response."
            )

    expected_answer, expected_ids = expected_mock_answer(request)
    if result.grounded_item_ids != expected_ids:
        raise ValueError(
            "Result references do not match the selected context evidence."
        )

    if result.answer != expected_answer:
        raise ValueError(
            "Result answer includes unsupported or incomplete claims."
        )

    assert_context_valid(request.context)
    return result


def validate_workflow_proposal(
    proposal: WorkflowProposal,
    context: ScreenContext | None = None,
    allowed_actions: set[str] | frozenset[str] | None = None,
) -> WorkflowProposal:
    """Validate a WorkflowProposal against schema, allowed actions, and source context."""
    if not isinstance(proposal, WorkflowProposal):
        raise ValueError("Proposal must be a WorkflowProposal instance.")

    validated = WorkflowProposal.model_validate(proposal.model_dump())

    if allowed_actions is not None and validated.proposed_action not in allowed_actions:
        raise ValueError(
            f"Unsupported workflow action: '{validated.proposed_action}'."
        )

    if context is not None:
        assert_context_valid(context)
        items_by_id = {item.item_id: item for item in context.items}
        missing_ids = [
            item_id
            for item_id in validated.supporting_item_ids
            if item_id not in items_by_id
        ]
        if missing_ids:
            raise ValueError(
                f"Proposal references unknown context item IDs: {sorted(missing_ids)}"
            )

        expected_sources = {
            (
                items_by_id[item_id].source.source_id,
                items_by_id[item_id].source.source_type,
                items_by_id[item_id].source.trust_level,
            )
            for item_id in validated.supporting_item_ids
        }
        actual_sources = {
            (source.source_id, source.source_type, source.trust_level)
            for source in validated.source_references
        }
        if actual_sources != expected_sources:
            raise ValueError(
                "Proposal source_references must exactly match supporting context items."
            )

    return validated
