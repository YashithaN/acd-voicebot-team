"""Week 2 tests: approval lifecycle, expiry, timeouts, bounded idempotent retries, cancellation."""

import time

import pytest

from workflow import (
    ApprovalError,
    ArgRule,
    RiskLevel,
    StateTransitionError,
    StepStatus,
    ToolRegistry,
    ToolSpec,
    WorkflowEngine,
    WorkflowPlan,
    WorkflowState,
    WorkflowStep,
    register_default_mock_tools,
)
from workflow.replay import DeterministicClock


def _consequential_plan(wf_id: str = "wf-apr") -> WorkflowPlan:
    return WorkflowPlan(
        workflow_id=wf_id,
        name="Consequential Plan",
        granted_scopes=("notes:read", "reminders:write"),
        steps=(
            WorkflowStep(
                step_id="s-read",
                title="Lookup Notes",
                tool_id="lookup_academic_notes",
                arguments={"course_code": "CS-402", "topic": "lab_deadline"},
                idempotency_key=f"{wf_id}-read",
            ),
            WorkflowStep(
                step_id="s-write",
                title="Create Study Reminder",
                tool_id="create_study_reminder",
                arguments={"title": "Lab Prep", "course_code": "CS-402", "day": "Friday"},
                depends_on=("s-read",),
                idempotency_key=f"{wf_id}-write",
                target_resource="mock://planner/reminders",
            ),
        ),
    )


def test_consequential_step_waits_for_explicit_approval_and_executes_once():
    clock = DeterministicClock()
    registry = register_default_mock_tools(ToolRegistry())
    engine = WorkflowEngine(registry=registry, clock_ms=clock.now_ms)

    paused = engine.run(_consequential_plan("wf-approve-flow"))
    assert paused.final_state == WorkflowState.AWAITING_APPROVAL
    assert paused.step_results["s-read"].status == StepStatus.COMPLETED
    assert paused.step_results["s-write"].status == StepStatus.AWAITING_APPROVAL
    assert "s-write" not in paused.outputs
    assert paused.pending_approval_id is not None

    completed = engine.submit_approval_decision(
        paused.pending_approval_id,
        decision="approved",
        actor="harshitha",
        reason="Looks good",
    )
    assert completed.final_state == WorkflowState.SUCCEEDED
    assert completed.step_results["s-write"].status == StepStatus.COMPLETED
    assert completed.outputs["s-write"]["status"] == "scheduled_mock"

    with pytest.raises(ApprovalError):
        engine.approval_manager.approve(paused.pending_approval_id, actor="harshitha")


def test_rejected_and_expired_approvals_never_execute_and_audit():
    clock = DeterministicClock(start_ms=10_000, step_ms=100)
    registry = register_default_mock_tools(ToolRegistry())
    engine = WorkflowEngine(registry=registry, clock_ms=clock.now_ms, approval_ttl_ms=5000)

    res1 = engine.run(_consequential_plan("wf-reject"))
    rejected = engine.submit_approval_decision(
        res1.pending_approval_id,
        decision="rejected",
        actor="harshitha",
        reason="Not needed",
    )
    assert rejected.final_state == WorkflowState.FAILED
    assert rejected.error_code == "APPROVAL_REJECTED"
    assert rejected.step_results["s-write"].status == StepStatus.REJECTED
    assert "s-write" not in rejected.outputs
    assert any(ev["event_type"] == "approval_rejected" for ev in rejected.audit_events)

    res2 = engine.run(_consequential_plan("wf-expire"))
    clock.advance(10_000)
    expired = engine.submit_approval_decision(
        res2.pending_approval_id,
        decision="approved",
        actor="harshitha",
    )
    assert expired.final_state == WorkflowState.FAILED
    assert expired.error_code == "APPROVAL_EXPIRED"
    assert expired.step_results["s-write"].status == StepStatus.TIMED_OUT
    assert "s-write" not in expired.outputs
    assert any(ev["event_type"] == "approval_expired" for ev in expired.audit_events)


def test_bounded_idempotent_retries_and_timeout_handling():
    attempts = {"flaky": 0}

    def flaky_idempotent(args):
        attempts["flaky"] += 1
        if attempts["flaky"] < 3:
            raise RuntimeError("Transient mock glitch")
        return {"ok": True, "attempt": attempts["flaky"]}

    def slow_tool(args):
        time.sleep(0.3)
        return {"ok": True}

    registry = ToolRegistry()
    registry.register(
        ToolSpec(
            tool_id="flaky_lookup",
            name="Flaky Lookup",
            description="Idempotent flaky mock",
            arg_schema={"q": ArgRule(arg_type="str")},
            is_consequential=False,
            is_idempotent=True,
            risk_level=RiskLevel.LOW,
        ),
        flaky_idempotent,
    )
    registry.register(
        ToolSpec(
            tool_id="slow_lookup",
            name="Slow Lookup",
            description="Timeout test mock",
            arg_schema={"q": ArgRule(arg_type="str")},
            is_consequential=False,
            is_idempotent=True,
            risk_level=RiskLevel.LOW,
            default_timeout_seconds=0.05,
        ),
        slow_tool,
    )

    engine = WorkflowEngine(registry=registry)
    retry_plan = WorkflowPlan(
        workflow_id="wf-retry-ok",
        name="Retry Success",
        steps=(
            WorkflowStep(
                step_id="s1",
                title="Flaky",
                tool_id="flaky_lookup",
                arguments={"q": "cs402"},
                max_retries=2,
            ),
        ),
    )
    ok_res = engine.run(retry_plan)
    assert ok_res.final_state == WorkflowState.SUCCEEDED
    assert ok_res.step_results["s1"].attempts == 3
    assert ok_res.outputs["s1"]["attempt"] == 3

    timeout_plan = WorkflowPlan(
        workflow_id="wf-timeout",
        name="Timeout",
        steps=(
            WorkflowStep(
                step_id="s1",
                title="Slow",
                tool_id="slow_lookup",
                arguments={"q": "cs402"},
                timeout_seconds=0.05,
            ),
        ),
    )
    t_res = engine.run(timeout_plan)
    assert t_res.final_state == WorkflowState.FAILED
    assert t_res.error_code == "STEP_TIMEOUT"
    assert t_res.step_results["s1"].status == StepStatus.TIMED_OUT


def test_cancellation_stops_pending_steps_and_blocks_succeeded_cancel():
    registry = register_default_mock_tools(ToolRegistry())
    engine = WorkflowEngine(registry=registry)

    paused = engine.run(_consequential_plan("wf-cancel"))
    assert paused.final_state == WorkflowState.AWAITING_APPROVAL

    cancelled = engine.cancel("wf-cancel", reason="User aborted")
    assert cancelled.final_state == WorkflowState.CANCELLED
    assert cancelled.step_results["s-write"].status == StepStatus.CANCELLED
    assert "s-write" not in cancelled.outputs

    with pytest.raises(StateTransitionError):
        engine.submit_approval_decision(paused.pending_approval_id, decision="approved")

    ok_plan = WorkflowPlan(
        workflow_id="wf-done",
        name="Done",
        granted_scopes=("notes:read",),
        steps=(
            WorkflowStep(
                step_id="s1",
                title="Lookup",
                tool_id="lookup_academic_notes",
                arguments={"course_code": "CS-402", "topic": "lab_deadline"},
            ),
        ),
    )
    engine.run(ok_plan)
    with pytest.raises(StateTransitionError):
        engine.cancel("wf-done")
