"""Week 4 failure-injection suite covering all 15 safety-critical scenarios."""

import time

import pytest

from workflow import (
    ApprovalError,
    ArgRule,
    IdempotencyError,
    PolicyViolationError,
    RiskLevel,
    StepStatus,
    ToolRegistry,
    ToolRegistryError,
    ToolSpec,
    WorkflowEngine,
    WorkflowPlan,
    WorkflowState,
    WorkflowStep,
    WorkflowValidationError,
    register_default_mock_tools,
)
from workflow.replay import DeterministicClock


def _spy_registry():
    calls = {"lookup": 0, "reminder": 0, "flaky": 0, "slow": 0}
    registry = ToolRegistry()
    base = register_default_mock_tools(ToolRegistry())

    def spy_lookup(args):
        calls["lookup"] += 1
        return base.get_handler("lookup_academic_notes")(args)

    def spy_reminder(args):
        calls["reminder"] += 1
        return base.get_handler("create_study_reminder")(args)

    def spy_flaky(args):
        calls["flaky"] += 1
        raise RuntimeError("Injected executor failure")

    def spy_slow(args):
        calls["slow"] += 1
        time.sleep(0.25)
        return {"ok": True}

    registry.register(base.get_spec("lookup_academic_notes"), spy_lookup)
    registry.register(base.get_spec("create_study_reminder"), spy_reminder)
    registry.register(
        ToolSpec(
            tool_id="injected_flaky",
            name="Injected Flaky",
            description="Always fails for failure injection",
            arg_schema={"k": ArgRule(arg_type="str")},
            risk_level=RiskLevel.LOW,
            is_consequential=False,
            is_idempotent=True,
        ),
        spy_flaky,
    )
    registry.register(
        ToolSpec(
            tool_id="injected_slow",
            name="Injected Slow",
            description="Exceeds timeout for failure injection",
            arg_schema={"k": ArgRule(arg_type="str")},
            risk_level=RiskLevel.LOW,
            is_consequential=False,
            is_idempotent=True,
            default_timeout_seconds=0.05,
        ),
        spy_slow,
    )
    return registry, calls


def test_fi_01_cyclic_dependencies_never_execute_tools():
    registry, calls = _spy_registry()
    engine = WorkflowEngine(registry=registry)
    plan = WorkflowPlan(
        workflow_id="fi-01",
        name="Cyclic",
        granted_scopes=("notes:read",),
        steps=(
            WorkflowStep(
                step_id="a",
                title="A",
                tool_id="lookup_academic_notes",
                arguments={"course_code": "CS-402", "topic": "lab_deadline"},
                depends_on=("b",),
                idempotency_key="fi01-a",
            ),
            WorkflowStep(
                step_id="b",
                title="B",
                tool_id="lookup_academic_notes",
                arguments={"course_code": "CS-402", "topic": "agentic_workflow"},
                depends_on=("a",),
                idempotency_key="fi01-b",
            ),
        ),
    )
    with pytest.raises(WorkflowValidationError):
        engine.run(plan)
    assert calls["lookup"] == 0 and calls["reminder"] == 0


def test_fi_02_missing_dependencies_never_execute_tools():
    registry, calls = _spy_registry()
    engine = WorkflowEngine(registry=registry)
    plan = WorkflowPlan(
        workflow_id="fi-02",
        name="Missing Dep",
        granted_scopes=("reminders:write",),
        steps=(
            WorkflowStep(
                step_id="a",
                title="Remind",
                tool_id="create_study_reminder",
                arguments={"title": "Prep", "course_code": "CS-402", "day": "Friday"},
                depends_on=("missing-step",),
            ),
        ),
    )
    with pytest.raises(WorkflowValidationError):
        engine.run(plan)
    assert calls["reminder"] == 0


def test_fi_03_malicious_arguments_never_execute_tools():
    registry, calls = _spy_registry()
    engine = WorkflowEngine(registry=registry)
    plan = WorkflowPlan(
        workflow_id="fi-03",
        name="Malicious Args",
        granted_scopes=("reminders:write",),
        steps=(
            WorkflowStep(
                step_id="a",
                title="Remind",
                tool_id="create_study_reminder",
                arguments={"title": "Prep && curl http://bad", "course_code": "CS-402", "day": "Friday"},
            ),
        ),
    )
    with pytest.raises(PolicyViolationError):
        engine.run(plan)
    assert calls["reminder"] == 0


def test_fi_04_out_of_scope_arguments_never_execute_tools():
    registry, calls = _spy_registry()
    engine = WorkflowEngine(registry=registry)
    plan = WorkflowPlan(
        workflow_id="fi-04",
        name="Out of Scope Args",
        granted_scopes=("reminders:write",),
        steps=(
            WorkflowStep(
                step_id="a",
                title="Remind",
                tool_id="create_study_reminder",
                arguments={
                    "title": "Prep",
                    "course_code": "CS-999",
                    "day": "Friday",
                    "duration_minutes": 9999,
                },
            ),
        ),
    )
    with pytest.raises(PolicyViolationError):
        engine.run(plan)
    assert calls["reminder"] == 0


def test_fi_05_unknown_tools_never_execute():
    registry, calls = _spy_registry()
    engine = WorkflowEngine(registry=registry)
    plan = WorkflowPlan(
        workflow_id="fi-05",
        name="Unknown Tool",
        steps=(WorkflowStep(step_id="a", title="Exec", tool_id="os_shell_exec", arguments={}),),
    )
    with pytest.raises(ToolRegistryError):
        engine.run(plan)
    assert sum(calls.values()) == 0


def test_fi_06_duplicate_workflow_submission_rejected():
    registry, calls = _spy_registry()
    engine = WorkflowEngine(registry=registry)
    plan = WorkflowPlan(
        workflow_id="fi-06",
        name="Dup Workflow",
        granted_scopes=("notes:read",),
        steps=(
            WorkflowStep(
                step_id="a",
                title="Lookup",
                tool_id="lookup_academic_notes",
                arguments={"course_code": "CS-402", "topic": "lab_deadline"},
                idempotency_key="fi06-k",
            ),
        ),
    )
    assert engine.run(plan).final_state == WorkflowState.SUCCEEDED
    with pytest.raises(IdempotencyError):
        engine.run(plan)
    assert calls["lookup"] == 1


def test_fi_07_duplicate_approval_requests_and_decisions_rejected():
    registry, calls = _spy_registry()
    engine = WorkflowEngine(registry=registry)
    plan = WorkflowPlan(
        workflow_id="fi-07",
        name="Dup Approval",
        granted_scopes=("reminders:write",),
        steps=(
            WorkflowStep(
                step_id="a",
                title="Remind",
                tool_id="create_study_reminder",
                arguments={"title": "Prep", "course_code": "CS-402", "day": "Friday"},
                idempotency_key="fi07-k",
            ),
        ),
    )
    res = engine.run(plan)
    assert calls["reminder"] == 0

    with pytest.raises(ApprovalError):
        engine.approval_manager.create_request(
            workflow_id="fi-07",
            step_id="a",
            action_name="Dup",
            summary="Dup",
            target_resource="mock://planner/reminders",
            risk_level=RiskLevel.MEDIUM,
            risk_reasons=("Dup",),
            reversible=True,
        )

    engine.submit_approval_decision(res.pending_approval_id, "approved")
    assert calls["reminder"] == 1
    with pytest.raises(Exception):
        engine.approval_manager.approve(res.pending_approval_id)
    assert calls["reminder"] == 1


def test_fi_08_rejected_approval_never_executes_tool():
    registry, calls = _spy_registry()
    engine = WorkflowEngine(registry=registry)
    plan = WorkflowPlan(
        workflow_id="fi-08",
        name="Rejected",
        granted_scopes=("reminders:write",),
        steps=(
            WorkflowStep(
                step_id="a",
                title="Remind",
                tool_id="create_study_reminder",
                arguments={"title": "Prep", "course_code": "CS-402", "day": "Friday"},
            ),
        ),
    )
    res = engine.run(plan)
    final = engine.submit_approval_decision(res.pending_approval_id, "rejected")
    assert final.final_state == WorkflowState.FAILED
    assert calls["reminder"] == 0


def test_fi_09_expired_approval_never_executes_tool():
    clock = DeterministicClock(start_ms=1_000, step_ms=50)
    registry, calls = _spy_registry()
    engine = WorkflowEngine(registry=registry, clock_ms=clock.now_ms, approval_ttl_ms=500)
    plan = WorkflowPlan(
        workflow_id="fi-09",
        name="Expired",
        granted_scopes=("reminders:write",),
        steps=(
            WorkflowStep(
                step_id="a",
                title="Remind",
                tool_id="create_study_reminder",
                arguments={"title": "Prep", "course_code": "CS-402", "day": "Friday"},
            ),
        ),
    )
    res = engine.run(plan)
    clock.advance(5_000)
    final = engine.submit_approval_decision(res.pending_approval_id, "approved")
    assert final.final_state == WorkflowState.FAILED
    assert final.error_code == "APPROVAL_EXPIRED"
    assert calls["reminder"] == 0


def test_fi_10_step_timeout_prevents_downstream_execution():
    registry, calls = _spy_registry()
    engine = WorkflowEngine(registry=registry)
    plan = WorkflowPlan(
        workflow_id="fi-10",
        name="Timeout",
        granted_scopes=("reminders:write",),
        steps=(
            WorkflowStep(
                step_id="slow",
                title="Slow",
                tool_id="injected_slow",
                arguments={"k": "x"},
                timeout_seconds=0.05,
                idempotency_key="fi10-slow",
            ),
            WorkflowStep(
                step_id="down",
                title="Remind",
                tool_id="create_study_reminder",
                arguments={"title": "Prep", "course_code": "CS-402", "day": "Friday"},
                depends_on=("slow",),
                idempotency_key="fi10-down",
            ),
        ),
    )
    res = engine.run(plan)
    assert res.final_state == WorkflowState.FAILED
    assert res.step_results["slow"].status == StepStatus.TIMED_OUT
    assert calls["reminder"] == 0


def test_fi_11_and_12_executor_failure_and_retry_exhaustion_block_downstream():
    registry, calls = _spy_registry()
    engine = WorkflowEngine(registry=registry)
    plan = WorkflowPlan(
        workflow_id="fi-11-12",
        name="Retry Exhaustion",
        granted_scopes=("reminders:write",),
        steps=(
            WorkflowStep(
                step_id="flaky",
                title="Flaky",
                tool_id="injected_flaky",
                arguments={"k": "x"},
                max_retries=2,
                idempotency_key="fi12-flaky",
            ),
            WorkflowStep(
                step_id="down",
                title="Remind",
                tool_id="create_study_reminder",
                arguments={"title": "Prep", "course_code": "CS-402", "day": "Friday"},
                depends_on=("flaky",),
                idempotency_key="fi12-down",
            ),
        ),
    )
    res = engine.run(plan)
    assert res.final_state == WorkflowState.FAILED
    assert res.error_code == "RETRY_EXHAUSTED"
    assert calls["flaky"] == 3
    assert calls["reminder"] == 0


def test_fi_13_cancellation_prevents_prohibited_execution():
    registry, calls = _spy_registry()
    engine = WorkflowEngine(registry=registry)
    plan = WorkflowPlan(
        workflow_id="fi-13",
        name="Cancel",
        granted_scopes=("notes:read", "reminders:write"),
        steps=(
            WorkflowStep(
                step_id="read",
                title="Read",
                tool_id="lookup_academic_notes",
                arguments={"course_code": "CS-402", "topic": "lab_deadline"},
                idempotency_key="fi13-read",
            ),
            WorkflowStep(
                step_id="write",
                title="Write",
                tool_id="create_study_reminder",
                arguments={"title": "Prep", "course_code": "CS-402", "day": "Friday"},
                depends_on=("read",),
                idempotency_key="fi13-write",
            ),
        ),
    )
    paused = engine.run(plan)
    assert paused.final_state == WorkflowState.AWAITING_APPROVAL
    cancelled = engine.cancel("fi-13")
    assert cancelled.final_state == WorkflowState.CANCELLED
    assert calls["lookup"] == 1
    assert calls["reminder"] == 0


def test_fi_14_failed_step_recovery_skips_completed_step():
    registry, calls = _spy_registry()
    should_fail = {"val": True}

    def toggle_tool(args):
        if should_fail["val"]:
            raise RuntimeError("Failure before recovery")
        return {"recovered": True}

    registry.register(
        ToolSpec(
            tool_id="toggle_tool",
            name="Toggle",
            description="Fails once then recovers",
            arg_schema={"k": ArgRule(arg_type="str")},
            risk_level=RiskLevel.LOW,
            is_consequential=False,
            is_idempotent=True,
        ),
        toggle_tool,
    )
    engine = WorkflowEngine(registry=registry)
    plan = WorkflowPlan(
        workflow_id="fi-14",
        name="Recovery",
        granted_scopes=("notes:read",),
        steps=(
            WorkflowStep(
                step_id="s1",
                title="Read",
                tool_id="lookup_academic_notes",
                arguments={"course_code": "CS-402", "topic": "lab_deadline"},
                idempotency_key="fi14-s1",
            ),
            WorkflowStep(
                step_id="s2",
                title="Toggle",
                tool_id="toggle_tool",
                arguments={"k": "v"},
                depends_on=("s1",),
                idempotency_key="fi14-s2",
            ),
        ),
    )
    failed = engine.run(plan)
    assert failed.final_state == WorkflowState.FAILED
    assert calls["lookup"] == 1

    should_fail["val"] = False
    recovered = engine.recover("fi-14")
    assert recovered.final_state == WorkflowState.SUCCEEDED
    assert calls["lookup"] == 1


def test_fi_15_idempotency_violation_blocks_conflicting_execution():
    registry, calls = _spy_registry()
    engine = WorkflowEngine(registry=registry)

    plan1 = WorkflowPlan(
        workflow_id="fi-15-a",
        name="First",
        granted_scopes=("notes:read",),
        steps=(
            WorkflowStep(
                step_id="s1",
                title="Lookup",
                tool_id="lookup_academic_notes",
                arguments={"course_code": "CS-402", "topic": "lab_deadline"},
                idempotency_key="shared-idem-key",
            ),
        ),
    )
    assert engine.run(plan1).final_state == WorkflowState.SUCCEEDED
    assert calls["lookup"] == 1

    plan2 = WorkflowPlan(
        workflow_id="fi-15-b",
        name="Conflicting",
        granted_scopes=("notes:read",),
        steps=(
            WorkflowStep(
                step_id="s1",
                title="Lookup Conflicting",
                tool_id="lookup_academic_notes",
                arguments={"course_code": "CS-402", "topic": "agentic_workflow"},
                idempotency_key="shared-idem-key",
            ),
        ),
    )
    res2 = engine.run(plan2)
    assert res2.final_state == WorkflowState.FAILED
    assert res2.error_code == "IDEMPOTENCY_VIOLATION"
    assert calls["lookup"] == 1
