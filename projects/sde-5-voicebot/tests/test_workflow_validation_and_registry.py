"""Week 2 tests: PlanValidator, ToolRegistry allow-list, and PolicyMatrix enforcement."""

import pytest

from workflow import (
    ArgRule,
    PlanValidator,
    PolicyMatrix,
    PolicyViolationError,
    RiskLevel,
    ToolRegistry,
    ToolRegistryError,
    ToolSpec,
    WorkflowPlan,
    WorkflowStep,
    WorkflowValidationError,
    register_default_mock_tools,
)


def _make_registry() -> ToolRegistry:
    return register_default_mock_tools(ToolRegistry())


def test_validator_orders_diamond_dag():
    registry = _make_registry()
    validator = PlanValidator(registry)
    plan = WorkflowPlan(
        workflow_id="wf-dag",
        name="Diamond DAG",
        granted_scopes=("notes:read", "reminders:write"),
        steps=(
            WorkflowStep(
                step_id="s3",
                title="Reminder",
                tool_id="create_study_reminder",
                arguments={"title": "Review", "course_code": "CS-402", "day": "Friday"},
                depends_on=("s1", "s2"),
                idempotency_key="k3",
            ),
            WorkflowStep(
                step_id="s1",
                title="Lookup 1",
                tool_id="lookup_academic_notes",
                arguments={"course_code": "CS-402", "topic": "lab_deadline"},
                idempotency_key="k1",
            ),
            WorkflowStep(
                step_id="s2",
                title="Lookup 2",
                tool_id="lookup_academic_notes",
                arguments={"course_code": "CS-402", "topic": "agentic_workflow"},
                depends_on=("s1",),
                idempotency_key="k2",
            ),
        ),
    )
    validated = validator.validate(plan)
    assert [s.step_id for s in validated.ordered_steps] == ["s1", "s2", "s3"]


def test_validator_rejects_missing_and_cyclic_dependencies():
    validator = PlanValidator(_make_registry())

    missing_plan = WorkflowPlan(
        workflow_id="wf-missing",
        name="Missing Dep",
        granted_scopes=("notes:read",),
        steps=(
            WorkflowStep(
                step_id="s1",
                title="Lookup",
                tool_id="lookup_academic_notes",
                arguments={"course_code": "CS-402", "topic": "lab_deadline"},
                depends_on=("nonexistent",),
            ),
        ),
    )
    with pytest.raises(WorkflowValidationError, match="missing step"):
        validator.validate(missing_plan)

    cyclic_plan = WorkflowPlan(
        workflow_id="wf-cycle",
        name="Cyclic",
        granted_scopes=("notes:read",),
        steps=(
            WorkflowStep(
                step_id="s1",
                title="A",
                tool_id="lookup_academic_notes",
                arguments={"course_code": "CS-402", "topic": "lab_deadline"},
                depends_on=("s2",),
                idempotency_key="c1",
            ),
            WorkflowStep(
                step_id="s2",
                title="B",
                tool_id="lookup_academic_notes",
                arguments={"course_code": "CS-402", "topic": "agentic_workflow"},
                depends_on=("s1",),
                idempotency_key="c2",
            ),
        ),
    )
    with pytest.raises(WorkflowValidationError, match="Cyclic"):
        validator.validate(cyclic_plan)


def test_registry_rejects_unknown_tools_and_duplicate_registration():
    registry = _make_registry()
    with pytest.raises(ToolRegistryError):
        registry.get_spec("delete_database")

    validator = PlanValidator(registry)
    plan = WorkflowPlan(
        workflow_id="wf-unknown",
        name="Unknown Tool",
        steps=(
            WorkflowStep(
                step_id="s1",
                title="Bad",
                tool_id="unregistered_tool",
                arguments={},
            ),
        ),
    )
    with pytest.raises(ToolRegistryError):
        validator.validate(plan)


def test_policy_matrix_blocks_scope_bypass_and_non_idempotent_retries():
    validator = PlanValidator(_make_registry())

    missing_scope_plan = WorkflowPlan(
        workflow_id="wf-scope",
        name="No Scope",
        granted_scopes=(),
        steps=(
            WorkflowStep(
                step_id="s1",
                title="Lookup",
                tool_id="lookup_academic_notes",
                arguments={"course_code": "CS-402", "topic": "lab_deadline"},
            ),
        ),
    )
    with pytest.raises(PolicyViolationError, match="missing required tool scopes"):
        validator.validate(missing_scope_plan)

    bypass_approval_plan = WorkflowPlan(
        workflow_id="wf-bypass",
        name="Bypass Approval",
        granted_scopes=("reminders:write",),
        steps=(
            WorkflowStep(
                step_id="s1",
                title="Reminder",
                tool_id="create_study_reminder",
                arguments={"title": "Test", "course_code": "CS-402", "day": "Friday"},
                requires_approval=False,
            ),
        ),
    )
    with pytest.raises(PolicyViolationError, match="cannot disable approval"):
        validator.validate(bypass_approval_plan)

    non_idempotent_retry_plan = WorkflowPlan(
        workflow_id="wf-retry",
        name="Non-idempotent retry",
        granted_scopes=("reminders:write",),
        steps=(
            WorkflowStep(
                step_id="s1",
                title="Reminder",
                tool_id="create_study_reminder",
                arguments={"title": "Test", "course_code": "CS-402", "day": "Friday"},
                max_retries=1,
            ),
        ),
    )
    with pytest.raises(PolicyViolationError, match="non-idempotent"):
        validator.validate(non_idempotent_retry_plan)


@pytest.mark.parametrize(
    "bad_args",
    [
        {"title": "../../etc/passwd", "course_code": "CS-402", "day": "Friday"},
        {"title": "test; rm -rf /", "course_code": "CS-402", "day": "Friday"},
        {"title": "<script>alert(1)</script>", "course_code": "CS-402", "day": "Friday"},
        {"title": "https://evil.example/hook", "course_code": "CS-402", "day": "Friday"},
        {"title": "DROP TABLE users;--", "course_code": "CS-402", "day": "Friday"},
        {"title": "Valid Title", "course_code": "CS-402", "day": "Sunday"},
        {"title": "Valid Title", "course_code": "CS-402", "day": "Friday", "duration_minutes": True},
        {"title": "Valid Title", "course_code": "CS-402", "day": "Friday", "extra": "x"},
    ],
)
def test_policy_matrix_rejects_malicious_and_out_of_scope_arguments(bad_args):
    validator = PlanValidator(_make_registry())
    plan = WorkflowPlan(
        workflow_id="wf-bad-args",
        name="Bad Args",
        granted_scopes=("reminders:write",),
        steps=(
            WorkflowStep(
                step_id="s1",
                title="Reminder",
                tool_id="create_study_reminder",
                arguments=bad_args,
            ),
        ),
    )
    with pytest.raises(PolicyViolationError):
        validator.validate(plan)


def test_policy_matrix_blocks_non_mock_tool_in_mock_mode():
    registry = ToolRegistry(PolicyMatrix(mock_only=True))
    non_mock_spec = ToolSpec(
        tool_id="real_http_call",
        name="Real HTTP",
        description="Not mock safe",
        arg_schema={"path": ArgRule(arg_type="str")},
        risk_level=RiskLevel.HIGH,
        is_consequential=True,
        is_idempotent=False,
        allowed_in_mock_mode=False,
    )
    registry.register(non_mock_spec, lambda args: {"ok": True})
    validator = PlanValidator(registry)
    plan = WorkflowPlan(
        workflow_id="wf-non-mock",
        name="Non-mock",
        steps=(
            WorkflowStep(
                step_id="s1",
                title="Call",
                tool_id="real_http_call",
                arguments={"path": "status"},
            ),
        ),
    )
    with pytest.raises(PolicyViolationError, match="mock-only"):
        validator.validate(plan)
