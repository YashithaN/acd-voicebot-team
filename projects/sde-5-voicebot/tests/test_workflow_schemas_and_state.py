"""Week 1 tests: canonical schemas, state machine transitions, and mock tools."""

import pytest

from workflow import (
    ApprovalRequest,
    ApprovalStatus,
    CREATE_STUDY_REMINDER_SPEC,
    DEFAULT_MOCK_TOOLS,
    LOOKUP_ACADEMIC_NOTES_SPEC,
    RiskLevel,
    StateTransitionError,
    ToolRegistry,
    ToolSpec,
    WorkflowPlan,
    WorkflowProposal,
    WorkflowResult,
    WorkflowState,
    WorkflowStateMachine,
    WorkflowStep,
    WorkflowValidationError,
    register_default_mock_tools,
)
from workflow import schemas as workflow_schemas


def test_canonical_schemas_defined_once():
    assert WorkflowPlan is workflow_schemas.WorkflowPlan
    assert WorkflowStep is workflow_schemas.WorkflowStep
    assert ToolSpec is workflow_schemas.ToolSpec
    assert ApprovalRequest is workflow_schemas.ApprovalRequest
    assert WorkflowResult is workflow_schemas.WorkflowResult
    assert WorkflowProposal is workflow_schemas.WorkflowProposal


def test_workflow_proposal_to_plan():
    step = WorkflowStep(
        step_id="step-1",
        title="Lookup notes",
        tool_id="lookup_academic_notes",
        arguments={"course_code": "CS-402", "topic": "speech_recognition"},
    )
    proposal = WorkflowProposal(
        proposal_id="prop-1",
        session_id="sess-1",
        source_transcript="Tell me about speech recognition",
        intent="lookup_notes",
        suggested_steps=(step,),
        confidence=0.92,
        grounded_item_ids=("ctx-1",),
    )
    plan = proposal.to_plan("wf-1", granted_scopes=("notes:read",))
    assert plan.workflow_id == "wf-1"
    assert plan.proposal_id == "prop-1"
    assert plan.granted_scopes == ("notes:read",)
    assert plan.metadata["intent"] == "lookup_notes"


def test_schema_validation_rejects_invalid_inputs():
    with pytest.raises(WorkflowValidationError):
        WorkflowStep(step_id="", title="t", tool_id="lookup_academic_notes")

    with pytest.raises(WorkflowValidationError):
        WorkflowPlan(workflow_id="wf", name="Empty", steps=())

    with pytest.raises(WorkflowValidationError):
        ApprovalRequest(
            approval_id="apr-1",
            workflow_id="wf-1",
            step_id="s1",
            action_name="Act",
            summary="Summary",
            target_resource="mock://local",
            risk_level=RiskLevel.MEDIUM,
            risk_reasons=("Reason",),
            reversible=True,
            created_at_ms=1000,
            expires_at_ms=1000,
            status=ApprovalStatus.PENDING,
        )


def test_state_machine_legal_transitions():
    sm = WorkflowStateMachine()
    assert sm.state == WorkflowState.DRAFT
    assert sm.transition(WorkflowState.RUNNING) == WorkflowState.RUNNING
    assert sm.transition(WorkflowState.AWAITING_APPROVAL) == WorkflowState.AWAITING_APPROVAL
    assert sm.transition(WorkflowState.PAUSED) == WorkflowState.PAUSED
    assert sm.transition(WorkflowState.RUNNING) == WorkflowState.RUNNING
    assert sm.transition(WorkflowState.SUCCEEDED) == WorkflowState.SUCCEEDED
    assert sm.is_terminal


@pytest.mark.parametrize(
    ("start", "target"),
    [
        (WorkflowState.DRAFT, WorkflowState.SUCCEEDED),
        (WorkflowState.DRAFT, WorkflowState.PAUSED),
        (WorkflowState.PAUSED, WorkflowState.SUCCEEDED),
        (WorkflowState.SUCCEEDED, WorkflowState.RUNNING),
        (WorkflowState.SUCCEEDED, WorkflowState.CANCELLED),
        (WorkflowState.FAILED, WorkflowState.RUNNING),
        (WorkflowState.CANCELLED, WorkflowState.RUNNING),
    ],
)
def test_state_machine_rejects_illegal_transitions(start, target):
    sm = WorkflowStateMachine(start)
    with pytest.raises(StateTransitionError):
        sm.transition(target)


def test_exactly_two_harmless_mock_tools_registered():
    assert len(DEFAULT_MOCK_TOOLS) == 2
    registry = register_default_mock_tools(ToolRegistry())
    specs = registry.list_tools()
    assert {spec.tool_id for spec in specs} == {
        "lookup_academic_notes",
        "create_study_reminder",
    }
    assert LOOKUP_ACADEMIC_NOTES_SPEC.is_consequential is False
    assert LOOKUP_ACADEMIC_NOTES_SPEC.is_idempotent is True
    assert CREATE_STUDY_REMINDER_SPEC.is_consequential is True
    assert CREATE_STUDY_REMINDER_SPEC.is_idempotent is False

    notes_out = registry.get_handler("lookup_academic_notes")(
        {"course_code": "CS-402", "topic": "agentic_workflow"}
    )
    assert notes_out["mode"] == "mock"
    rem_out = registry.get_handler("create_study_reminder")(
        {"title": "Study Session", "course_code": "CS-402", "day": "Friday"}
    )
    assert rem_out["mode"] == "mock"
    assert rem_out["status"] == "scheduled_mock"
