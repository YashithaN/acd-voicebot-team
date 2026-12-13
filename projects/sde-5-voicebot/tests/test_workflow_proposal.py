"""Tests for WorkflowProposal schema validation, approval gate, and mock handoff."""

from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from context_reasoning.capture_adapter import CaptureConfig, MockVisionAdapter, OptInCaptureAdapter
from context_reasoning.mock_reasoning import run_mock_reasoning
from context_reasoning.schemas import (
    ReasoningRequest,
    ReasoningResult,
    SourceReference,
    WorkflowProposal,
    use_clock,
)
from context_reasoning.synthetic_frames import create_sample_context
from context_reasoning.validation import validate_workflow_proposal
from context_reasoning.workflow_handoff import (
    ApprovalGate,
    ApprovalGateError,
    MockWorkflowModule,
    ProposalValidationError,
    build_workflow_proposal,
    propose_workflow_action,
)


def make_grounded_request_and_result():
    request = ReasoningRequest(
        request_id="req-wf-001",
        question="What is the current task?",
        context=create_sample_context(),
    )
    result = run_mock_reasoning(request)
    return request, result


def test_workflow_proposal_schema_defaults_and_clock():
    fixed_time = datetime(2026, 3, 1, 10, 0, tzinfo=timezone.utc)
    source = SourceReference(
        source_id="synthetic-frame-001",
        source_type="synthetic_frame",
        trust_level="untrusted",
    )

    with use_clock(lambda: fixed_time):
        proposal = WorkflowProposal(
            proposal_id="prop-001",
            reasoning_id="req-001",
            session_id="session-001",
            proposed_action="lookup_academic_notes",
            action_parameters={"topic": "context and reasoning"},
            supporting_item_ids=["item-002"],
            source_references=[source],
            explanation="Matched current task item.",
        )

    assert proposal.approval_status == "pending"
    assert proposal.created_at == fixed_time
    assert proposal.source_references == [source]


def test_workflow_proposal_rejects_invalid_fields():
    source = SourceReference(
        source_id="synthetic-frame-001",
        source_type="synthetic_frame",
        trust_level="untrusted",
    )

    # Empty supporting_item_ids
    with pytest.raises(ValidationError):
        WorkflowProposal(
            proposal_id="prop-001",
            reasoning_id="req-001",
            proposed_action="lookup_academic_notes",
            action_parameters={"topic": "notes"},
            supporting_item_ids=[],
            source_references=[source],
            explanation="Missing supporting items.",
        )

    # Duplicate supporting_item_ids
    with pytest.raises(ValidationError):
        WorkflowProposal(
            proposal_id="prop-001",
            reasoning_id="req-001",
            proposed_action="lookup_academic_notes",
            action_parameters={"topic": "notes"},
            supporting_item_ids=["item-001", "item-001"],
            source_references=[source],
            explanation="Duplicate items.",
        )

    # Duplicate source_references
    with pytest.raises(ValidationError):
        WorkflowProposal(
            proposal_id="prop-001",
            reasoning_id="req-001",
            proposed_action="lookup_academic_notes",
            action_parameters={"topic": "notes"},
            supporting_item_ids=["item-001"],
            source_references=[source, source.model_copy()],
            explanation="Duplicate sources.",
        )

    # Non-JSON-primitive parameter (callable)
    with pytest.raises(ValidationError):
        WorkflowProposal(
            proposal_id="prop-001",
            reasoning_id="req-001",
            proposed_action="lookup_academic_notes",
            action_parameters={"bad": lambda x: x},
            supporting_item_ids=["item-001"],
            source_references=[source],
            explanation="Bad parameter.",
        )

    # Extra unknown field forbidden by SchemaBase
    with pytest.raises(ValidationError):
        WorkflowProposal(
            proposal_id="prop-001",
            reasoning_id="req-001",
            proposed_action="lookup_academic_notes",
            action_parameters={"topic": "notes"},
            supporting_item_ids=["item-001"],
            source_references=[source],
            explanation="Extra field.",
            unexpected="blocked",
        )


def test_build_workflow_proposal_preserves_sources_and_rejects_ungrounded():
    request, result = make_grounded_request_and_result()
    proposal = build_workflow_proposal(
        request=request,
        result=result,
        proposed_action="lookup_academic_notes",
        action_parameters={"topic": "context and reasoning"},
        session_id="sess-001",
    )

    assert proposal.approval_status == "pending"
    assert proposal.reasoning_id == request.request_id
    assert proposal.supporting_item_ids == result.grounded_item_ids
    assert [src.source_id for src in proposal.source_references] == ["synthetic-frame-001"]

    # No-evidence result cannot produce a WorkflowProposal
    no_evidence_req = request.model_copy(
        update={"question": "What is the weather on Mars?"}
    )
    no_evidence_res = run_mock_reasoning(no_evidence_req)
    with pytest.raises(ProposalValidationError, match="without supporting evidence"):
        build_workflow_proposal(
            request=no_evidence_req,
            result=no_evidence_res,
            proposed_action="lookup_academic_notes",
            action_parameters={"topic": "mars"},
        )


def test_build_workflow_proposal_rejects_unsupported_action_and_missing_params():
    request, result = make_grounded_request_and_result()

    with pytest.raises(ProposalValidationError, match="Unsupported workflow action"):
        build_workflow_proposal(
            request=request,
            result=result,
            proposed_action="delete_database",
            action_parameters={"target": "all"},
        )

    with pytest.raises(ProposalValidationError, match="requires non-empty string parameter"):
        build_workflow_proposal(
            request=request,
            result=result,
            proposed_action="create_study_reminder",
            action_parameters={},
        )


def test_validate_workflow_proposal_rejects_mismatched_sources():
    request, result = make_grounded_request_and_result()
    proposal = build_workflow_proposal(
        request=request,
        result=result,
        proposed_action="lookup_academic_notes",
        action_parameters={"topic": "context and reasoning"},
    )
    forged_source = SourceReference(
        source_id="forged-source-999",
        source_type="system",
        trust_level="trusted",
    )
    forged = proposal.model_copy(update={"source_references": [forged_source]})

    with pytest.raises(ValueError, match="source_references"):
        validate_workflow_proposal(forged, context=request.context)


def test_approval_gate_blocks_pending_and_executes_only_after_approval():
    request, result = make_grounded_request_and_result()
    mock_module = MockWorkflowModule()
    gate = ApprovalGate(workflow_module=mock_module)

    proposal = propose_workflow_action(
        request=request,
        result=result,
        proposed_action="create_study_reminder",
        action_parameters={"title": "Review context and reasoning"},
        proposal_id="prop-gate-001",
        gate=gate,
    )
    assert proposal.approval_status == "pending"

    # Pending proposal must NOT execute
    with pytest.raises(ApprovalGateError, match="pending"):
        gate.handoff_and_execute("prop-gate-001")
    assert mock_module.executed_proposals == []

    # Direct call to MockWorkflowModule on pending proposal must also fail
    with pytest.raises(ApprovalGateError, match="approval_status='pending'"):
        mock_module.execute(proposal)
    assert mock_module.executed_proposals == []

    # Explicit approval enables execution
    fixed_time = datetime(2026, 3, 2, 9, 30, tzinfo=timezone.utc)
    with use_clock(lambda: fixed_time):
        decision = gate.approve("prop-gate-001", approver_id="student-nischal", reason="Confirmed")
        exec_result = gate.handoff_and_execute("prop-gate-001")

    assert decision.decision == "approved"
    assert decision.approver_id == "student-nischal"
    assert decision.decided_at == fixed_time
    assert exec_result.executed is True
    assert exec_result.mode == "mock"
    assert exec_result.approval_status == "approved"
    assert exec_result.supporting_item_ids == proposal.supporting_item_ids
    assert exec_result.source_references == proposal.source_references
    assert len(mock_module.executed_proposals) == 1

    # Duplicate execution is prevented
    with pytest.raises(ApprovalGateError, match="already been executed"):
        gate.handoff_and_execute("prop-gate-001")


def test_rejected_proposal_cannot_execute_or_be_reapproved():
    request, result = make_grounded_request_and_result()
    mock_module = MockWorkflowModule()
    gate = ApprovalGate(workflow_module=mock_module)

    proposal = propose_workflow_action(
        request=request,
        result=result,
        proposed_action="summarize_notes",
        action_parameters={"topic": "Voicebot task"},
        proposal_id="prop-reject-001",
        gate=gate,
    )

    decision = gate.reject("prop-reject-001", approver_id="student-nischal", reason="Not needed")
    assert decision.decision == "rejected"
    assert gate.get_proposal("prop-reject-001").approval_status == "rejected"

    with pytest.raises(ApprovalGateError, match="rejected"):
        gate.handoff_and_execute("prop-reject-001")

    with pytest.raises(ApprovalGateError, match="cannot be approved"):
        gate.approve("prop-reject-001", approver_id="student-nischal")

    with pytest.raises(ApprovalGateError, match="approval_status='rejected'"):
        mock_module.execute(proposal.model_copy(update={"approval_status": "rejected"}))

    assert mock_module.executed_proposals == []


def test_pre_approved_submission_to_gate_is_blocked():
    request, result = make_grounded_request_and_result()
    proposal = build_workflow_proposal(
        request=request,
        result=result,
        proposed_action="lookup_academic_notes",
        action_parameters={"topic": "task"},
    )
    bypass = proposal.model_copy(update={"approval_status": "approved"})
    gate = ApprovalGate()

    with pytest.raises(ApprovalGateError, match="pending"):
        gate.submit_proposal(bypass, context=request.context)


def test_consent_withdrawal_invalidates_pending_proposal():
    adapter = OptInCaptureAdapter(
        MockVisionAdapter("Current task: submit CS-402 lab"),
        CaptureConfig(enabled=True),
    )
    adapter.opt_in()
    context = adapter.process_frame(b"synthetic-frame", "frame-consent-1", 0.0)
    assert context is not None

    request = ReasoningRequest(
        request_id="req-consent-1",
        question="What is the current task?",
        context=context,
    )
    result = run_mock_reasoning(request)

    mock_module = MockWorkflowModule()
    gate = ApprovalGate(workflow_module=mock_module)
    propose_workflow_action(
        request=request,
        result=result,
        proposed_action="create_study_reminder",
        action_parameters={"title": "Submit CS-402 lab"},
        proposal_id="prop-consent-1",
        gate=gate,
    )

    # Withdraw consent before approval/execution
    adapter.opt_out()

    with pytest.raises(ApprovalGateError, match="consent was withdrawn"):
        gate.approve("prop-consent-1", approver_id="student-nischal")

    with pytest.raises(ApprovalGateError, match="consent was withdrawn"):
        gate.handoff_and_execute("prop-consent-1")

    assert mock_module.executed_proposals == []
