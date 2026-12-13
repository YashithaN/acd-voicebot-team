"""Validated workflow proposal construction, approval gate, and mock handoff.

No external actions are executed automatically. Every WorkflowProposal starts as
``pending`` and requires explicit approval before the mock workflow module can
execute it.
"""

from threading import RLock
from typing import Any, Mapping, Protocol

from pydantic import ValidationError

from .mock_reasoning import _is_injection_clause
from .schemas import (
    ApprovalDecision,
    ReasoningRequest,
    ReasoningResult,
    ScreenContext,
    SourceReference,
    WorkflowExecutionResult,
    WorkflowProposal,
)
from .validation import (
    is_context_valid,
    validate_request,
    validate_result,
    validate_workflow_proposal,
)


class WorkflowHandoffError(ValueError):
    """Base exception for workflow proposal, validation, and handoff failures."""


class ProposalValidationError(WorkflowHandoffError):
    """Raised when a WorkflowProposal is invalid, ungrounded, or unsupported."""


class ApprovalGateError(WorkflowHandoffError):
    """Raised when execution is blocked by the approval gate or consent state."""


SUPPORTED_WORKFLOW_ACTIONS: dict[str, tuple[str, ...]] = {
    "lookup_academic_notes": ("topic",),
    "create_study_reminder": ("title",),
    "summarize_notes": ("topic",),
    "draft_study_plan": ("goal",),
}


def _check_parameters_safe(
    proposed_action: str,
    action_parameters: Mapping[str, Any],
    action_specs: Mapping[str, tuple[str, ...]] = SUPPORTED_WORKFLOW_ACTIONS,
) -> dict[str, Any]:
    """Validate required parameters and reject injection-bearing parameter values."""
    if proposed_action not in action_specs:
        raise ProposalValidationError(
            f"Unsupported workflow action: '{proposed_action}'."
        )

    params = dict(action_parameters)
    required_keys = action_specs[proposed_action]
    for key in required_keys:
        val = params.get(key)
        if not isinstance(val, str) or not val.strip():
            raise ProposalValidationError(
                f"Action '{proposed_action}' requires non-empty string parameter '{key}'."
            )

    def _scan_value(value: Any) -> None:
        if isinstance(value, str):
            if _is_injection_clause(value):
                raise ProposalValidationError(
                    "Action parameters must not contain instruction-override or secret-exfiltration text."
                )
        elif isinstance(value, list):
            for entry in value:
                _scan_value(entry)
        elif isinstance(value, dict):
            for entry in value.values():
                _scan_value(entry)

    _scan_value(params)
    return params


def _extract_source_references(
    context: ScreenContext,
    supporting_item_ids: list[str],
) -> list[SourceReference]:
    """Collect unique SourceReferences for the grounded context items in order."""
    items_by_id = {item.item_id: item for item in context.items}
    sources: list[SourceReference] = []
    seen_keys: set[tuple[str, str, str]] = set()

    for item_id in supporting_item_ids:
        item = items_by_id.get(item_id)
        if item is None:
            raise ProposalValidationError(
                f"Supporting item ID '{item_id}' does not exist in context."
            )
        src = item.source.model_copy(deep=True)
        key = (src.source_id, src.source_type, src.trust_level)
        if key not in seen_keys:
            seen_keys.add(key)
            sources.append(src)

    return sources


def build_workflow_proposal(
    request: ReasoningRequest,
    result: ReasoningResult,
    proposed_action: str,
    action_parameters: Mapping[str, Any] | None = None,
    proposal_id: str | None = None,
    session_id: str | None = None,
    explanation: str | None = None,
    allowed_actions: set[str] | frozenset[str] | None = None,
) -> WorkflowProposal:
    """Create a pending, schema-validated WorkflowProposal from grounded reasoning."""
    try:
        validate_request(request)
        validate_result(request, result)
    except ValueError as error:
        raise ProposalValidationError(str(error)) from error

    if not result.grounded_item_ids or result.confidence <= 0.0:
        raise ProposalValidationError(
            "Cannot build WorkflowProposal without supporting evidence."
        )

    valid_actions = (
        frozenset(allowed_actions)
        if allowed_actions is not None
        else frozenset(SUPPORTED_WORKFLOW_ACTIONS)
    )
    cleaned_action = proposed_action.strip() if isinstance(proposed_action, str) else ""
    if cleaned_action not in valid_actions:
        raise ProposalValidationError(
            f"Unsupported workflow action: '{cleaned_action}'."
        )

    params = _check_parameters_safe(cleaned_action, action_parameters or {})
    source_references = _extract_source_references(
        request.context,
        list(result.grounded_item_ids),
    )

    resolved_explanation = (
        explanation.strip()
        if isinstance(explanation, str) and explanation.strip()
        else result.answer
    )
    if _is_injection_clause(resolved_explanation):
        raise ProposalValidationError(
            "Proposal explanation contains untrusted instruction-override content."
        )

    resolved_proposal_id = (
        proposal_id.strip()
        if isinstance(proposal_id, str) and proposal_id.strip()
        else f"proposal-{request.request_id}"
    )

    try:
        proposal = WorkflowProposal(
            proposal_id=resolved_proposal_id,
            reasoning_id=request.request_id,
            session_id=session_id,
            proposed_action=cleaned_action,
            action_parameters=params,
            supporting_item_ids=list(result.grounded_item_ids),
            source_references=source_references,
            explanation=resolved_explanation,
            approval_status="pending",
        )
        return validate_workflow_proposal(
            proposal,
            context=request.context,
            allowed_actions=valid_actions,
        )
    except (ValidationError, ValueError) as error:
        raise ProposalValidationError(str(error)) from error


class WorkflowModule(Protocol):
    """Downstream workflow execution interface receiving approved proposals."""

    def execute(self, proposal: WorkflowProposal) -> WorkflowExecutionResult:
        """Execute an explicitly approved workflow proposal."""


class MockWorkflowModule:
    """Deterministic in-memory mock workflow module.

    Performs no network requests, OS commands, or external side effects.
    Independently rejects any proposal that is invalid, unapproved, or unsupported.
    """

    def __init__(
        self,
        supported_actions: Mapping[str, tuple[str, ...]] | None = None,
    ) -> None:
        self.supported_actions = dict(
            supported_actions or SUPPORTED_WORKFLOW_ACTIONS
        )
        self._executed_proposals: list[WorkflowExecutionResult] = []

    @property
    def executed_proposals(self) -> list[WorkflowExecutionResult]:
        """Return a copy of all mock executions performed so far."""
        return list(self._executed_proposals)

    def execute(self, proposal: WorkflowProposal) -> WorkflowExecutionResult:
        """Execute a validated, explicitly approved proposal in deterministic mock mode."""
        if not isinstance(proposal, WorkflowProposal):
            raise ProposalValidationError("Proposal must be a WorkflowProposal.")

        try:
            validated = WorkflowProposal.model_validate(proposal.model_dump())
        except ValidationError as error:
            raise ProposalValidationError(
                f"Invalid WorkflowProposal: {error}"
            ) from error

        if validated.approval_status != "approved":
            raise ApprovalGateError(
                f"Workflow execution blocked: proposal '{validated.proposal_id}' "
                f"has approval_status='{validated.approval_status}'."
            )

        _check_parameters_safe(
            validated.proposed_action,
            validated.action_parameters,
            action_specs=self.supported_actions,
        )

        source_ids = [src.source_id for src in validated.source_references]
        output = {
            "status": "mock_completed",
            "action": validated.proposed_action,
            "parameters": dict(validated.action_parameters),
            "source_ids": source_ids,
            "supporting_item_ids": list(validated.supporting_item_ids),
        }

        result = WorkflowExecutionResult(
            proposal_id=validated.proposal_id,
            reasoning_id=validated.reasoning_id,
            proposed_action=validated.proposed_action,
            approval_status="approved",
            executed=True,
            mode="mock",
            supporting_item_ids=list(validated.supporting_item_ids),
            source_references=[
                src.model_copy(deep=True) for src in validated.source_references
            ],
            output=output,
        )
        self._executed_proposals.append(result)
        return result


class ApprovalGate:
    """Thread-safe human-in-the-loop approval gate and workflow handoff coordinator."""

    def __init__(
        self,
        workflow_module: WorkflowModule | None = None,
        allowed_actions: set[str] | frozenset[str] | None = None,
    ) -> None:
        self._lock = RLock()
        self._workflow_module: WorkflowModule = workflow_module or MockWorkflowModule()
        self._allowed_actions = (
            frozenset(allowed_actions)
            if allowed_actions is not None
            else frozenset(SUPPORTED_WORKFLOW_ACTIONS)
        )
        self._proposals: dict[str, WorkflowProposal] = {}
        self._contexts: dict[str, ScreenContext] = {}
        self._decisions: dict[str, ApprovalDecision] = {}
        self._executed: dict[str, WorkflowExecutionResult] = {}

    @property
    def allowed_actions(self) -> frozenset[str]:
        """Return the set of workflow action identifiers allowed by this gate."""
        return self._allowed_actions

    def submit_proposal(
        self,
        proposal: WorkflowProposal,
        context: ScreenContext | None = None,
    ) -> WorkflowProposal:
        """Validate and register a new proposal in the pending state."""
        if not isinstance(proposal, WorkflowProposal):
            raise ProposalValidationError("Proposal must be a WorkflowProposal.")

        try:
            validated = validate_workflow_proposal(
                proposal,
                context=context,
                allowed_actions=self._allowed_actions,
            )
            _check_parameters_safe(
                validated.proposed_action,
                validated.action_parameters,
                action_specs={
                    action: SUPPORTED_WORKFLOW_ACTIONS[action]
                    for action in self._allowed_actions
                    if action in SUPPORTED_WORKFLOW_ACTIONS
                },
            )
            if _is_injection_clause(validated.explanation):
                raise ProposalValidationError(
                    "Proposal explanation contains untrusted instruction-override content."
                )
        except (ValidationError, ValueError) as error:
            raise ProposalValidationError(str(error)) from error

        if validated.approval_status != "pending":
            raise ApprovalGateError(
                "Newly submitted proposals must start with approval_status='pending'."
            )

        with self._lock:
            if validated.proposal_id in self._proposals:
                raise ProposalValidationError(
                    f"Duplicate proposal_id '{validated.proposal_id}'."
                )
            stored = validated.model_copy(deep=True)
            self._proposals[stored.proposal_id] = stored
            if context is not None:
                self._contexts[stored.proposal_id] = context
            return stored.model_copy(deep=True)

    def get_proposal(self, proposal_id: str) -> WorkflowProposal:
        """Return a defensive copy of a registered WorkflowProposal."""
        with self._lock:
            proposal = self._proposals.get(proposal_id)
            if proposal is None:
                raise ApprovalGateError(f"Unknown proposal_id '{proposal_id}'.")
            return proposal.model_copy(deep=True)

    def get_decision(self, proposal_id: str) -> ApprovalDecision | None:
        """Return the recorded ApprovalDecision for proposal_id, if any."""
        with self._lock:
            decision = self._decisions.get(proposal_id)
            return decision.model_copy(deep=True) if decision is not None else None

    def _assert_bound_context_active(
        self,
        proposal_id: str,
        proposal: WorkflowProposal,
        message: str,
    ) -> ScreenContext | None:
        """Invalidate a pending proposal and raise if its bound context lost consent."""
        bound_context = self._contexts.get(proposal_id)
        if bound_context is not None and not is_context_valid(bound_context):
            if proposal.approval_status == "pending":
                proposal.approval_status = "rejected"
                self._decisions[proposal_id] = ApprovalDecision(
                    proposal_id=proposal_id,
                    decision="rejected",
                    approver_id="system:consent-guard",
                    reason="Pending proposal invalidated due to consent withdrawal.",
                )
            raise ApprovalGateError(message)
        return bound_context

    def approve(
        self,
        proposal_id: str,
        approver_id: str,
        reason: str = "Approved by user",
    ) -> ApprovalDecision:
        """Explicitly approve a pending proposal after verifying consent is still active."""
        with self._lock:
            proposal = self._proposals.get(proposal_id)
            if proposal is None:
                raise ApprovalGateError(f"Unknown proposal_id '{proposal_id}'.")

            if proposal.approval_status != "pending":
                raise ApprovalGateError(
                    f"Proposal '{proposal_id}' cannot be approved from status "
                    f"'{proposal.approval_status}'."
                )

            self._assert_bound_context_active(
                proposal_id,
                proposal,
                "Cannot approve proposal because capture consent was withdrawn.",
            )

            try:
                decision = ApprovalDecision(
                    proposal_id=proposal_id,
                    decision="approved",
                    approver_id=approver_id,
                    reason=reason,
                )
            except ValidationError as error:
                raise ApprovalGateError(str(error)) from error

            proposal.approval_status = "approved"
            self._decisions[proposal_id] = decision
            return decision.model_copy(deep=True)

    def reject(
        self,
        proposal_id: str,
        approver_id: str,
        reason: str = "Rejected by user",
    ) -> ApprovalDecision:
        """Explicitly reject a pending proposal."""
        with self._lock:
            proposal = self._proposals.get(proposal_id)
            if proposal is None:
                raise ApprovalGateError(f"Unknown proposal_id '{proposal_id}'.")

            if proposal.approval_status != "pending":
                raise ApprovalGateError(
                    f"Proposal '{proposal_id}' cannot be rejected from status "
                    f"'{proposal.approval_status}'."
                )

            try:
                decision = ApprovalDecision(
                    proposal_id=proposal_id,
                    decision="rejected",
                    approver_id=approver_id,
                    reason=reason,
                )
            except ValidationError as error:
                raise ApprovalGateError(str(error)) from error

            proposal.approval_status = "rejected"
            self._decisions[proposal_id] = decision
            return decision.model_copy(deep=True)

    def handoff_and_execute(self, proposal_id: str) -> WorkflowExecutionResult:
        """Hand off an explicitly approved proposal to the workflow module for execution."""
        with self._lock:
            proposal = self._proposals.get(proposal_id)
            if proposal is None:
                raise ApprovalGateError(f"Unknown proposal_id '{proposal_id}'.")

            if proposal_id in self._executed:
                raise ApprovalGateError(
                    f"Proposal '{proposal_id}' has already been executed."
                )

            bound_context = self._assert_bound_context_active(
                proposal_id,
                proposal,
                "Workflow execution blocked because capture consent was withdrawn.",
            )

            if proposal.approval_status == "pending":
                raise ApprovalGateError(
                    f"Proposal '{proposal_id}' is pending explicit approval."
                )
            if proposal.approval_status == "rejected":
                raise ApprovalGateError(
                    f"Proposal '{proposal_id}' was rejected and cannot execute."
                )

            decision = self._decisions.get(proposal_id)
            if decision is None or decision.decision != "approved":
                raise ApprovalGateError(
                    f"Proposal '{proposal_id}' lacks a recorded approval decision."
                )

            try:
                validate_workflow_proposal(
                    proposal,
                    context=bound_context,
                    allowed_actions=self._allowed_actions,
                )
            except (ValidationError, ValueError) as error:
                raise ProposalValidationError(str(error)) from error

            execution_result = self._workflow_module.execute(
                proposal.model_copy(deep=True)
            )

            if execution_result.proposal_id != proposal.proposal_id:
                raise WorkflowHandoffError(
                    "Workflow execution result proposal_id mismatch."
                )
            if execution_result.reasoning_id != proposal.reasoning_id:
                raise WorkflowHandoffError(
                    "Workflow execution result reasoning_id mismatch."
                )
            if execution_result.supporting_item_ids != proposal.supporting_item_ids:
                raise WorkflowHandoffError(
                    "Workflow execution result did not preserve supporting_item_ids."
                )
            if execution_result.source_references != proposal.source_references:
                raise WorkflowHandoffError(
                    "Workflow execution result did not preserve source_references."
                )

            self._executed[proposal_id] = execution_result
            return execution_result.model_copy(deep=True)


def propose_workflow_action(
    request: ReasoningRequest,
    result: ReasoningResult,
    proposed_action: str,
    action_parameters: Mapping[str, Any] | None = None,
    proposal_id: str | None = None,
    session_id: str | None = None,
    explanation: str | None = None,
    gate: ApprovalGate | None = None,
) -> WorkflowProposal:
    """Build a pending WorkflowProposal and optionally register it in an ApprovalGate."""
    allowed_actions = gate.allowed_actions if gate is not None else None
    proposal = build_workflow_proposal(
        request=request,
        result=result,
        proposed_action=proposed_action,
        action_parameters=action_parameters,
        proposal_id=proposal_id,
        session_id=session_id,
        explanation=explanation,
        allowed_actions=allowed_actions,
    )
    if gate is not None:
        return gate.submit_proposal(proposal, context=request.context)
    return proposal
