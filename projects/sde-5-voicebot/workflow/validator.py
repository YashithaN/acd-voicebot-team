"""Workflow plan validator: dependency DAG, cycle, tool, argument, and policy checks."""

from collections import deque
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from workflow.audit import AuditLogger
from workflow.policy import PolicyDecision
from workflow.schemas import (
    WorkflowError,
    WorkflowPlan,
    WorkflowStep,
    WorkflowValidationError,
)
from workflow.tool_registry import ToolRegistry


@dataclass(frozen=True)
class ValidatedPlan:
    """Result of validating a WorkflowPlan."""

    plan: WorkflowPlan
    ordered_steps: Tuple[WorkflowStep, ...]
    policy_decisions: Dict[str, PolicyDecision]


class PlanValidator:
    """Validates workflow structure, DAG dependencies, tools, scopes, and arguments."""

    def __init__(
        self,
        registry: ToolRegistry,
        audit_logger: Optional[AuditLogger] = None,
    ) -> None:
        self._registry = registry
        self._audit = audit_logger

    def validate(self, plan: WorkflowPlan) -> ValidatedPlan:
        """Validate a WorkflowPlan or raise WorkflowError on any violation."""
        if not isinstance(plan, WorkflowPlan):
            raise WorkflowValidationError("plan must be a WorkflowPlan instance.")

        try:
            step_map = self._index_unique_steps(plan)
            ordered_steps = self._topological_sort(plan, step_map)
            policy_decisions: Dict[str, PolicyDecision] = {}
            for step in ordered_steps:
                decision = self._registry.validate_step(step, plan.granted_scopes)
                policy_decisions[step.step_id] = decision
        except WorkflowError as exc:
            if self._audit is not None:
                self._audit.record(
                    workflow_id=plan.workflow_id,
                    event_type="validation_failed",
                    outcome="rejected",
                    details={"error_code": exc.error_code, "reason": str(exc)},
                )
            raise

        if self._audit is not None:
            self._audit.record(
                workflow_id=plan.workflow_id,
                event_type="validation_succeeded",
                outcome="ok",
                details={
                    "step_count": len(ordered_steps),
                    "execution_order": [s.step_id for s in ordered_steps],
                },
            )

        return ValidatedPlan(
            plan=plan,
            ordered_steps=tuple(ordered_steps),
            policy_decisions=policy_decisions,
        )

    def _index_unique_steps(self, plan: WorkflowPlan) -> Dict[str, WorkflowStep]:
        step_map: Dict[str, WorkflowStep] = {}
        seen_idempotency_keys: set[str] = set()

        for step in plan.steps:
            if step.step_id in step_map:
                raise WorkflowValidationError(
                    f"Duplicate step_id '{step.step_id}' in workflow '{plan.workflow_id}'."
                )
            if step.idempotency_key in seen_idempotency_keys:
                raise WorkflowValidationError(
                    f"Duplicate idempotency_key '{step.idempotency_key}' in workflow '{plan.workflow_id}'."
                )
            seen_idempotency_keys.add(step.idempotency_key or "")
            step_map[step.step_id] = step

        return step_map

    def _topological_sort(
        self,
        plan: WorkflowPlan,
        step_map: Dict[str, WorkflowStep],
    ) -> List[WorkflowStep]:
        in_degree: Dict[str, int] = {step.step_id: 0 for step in plan.steps}
        dependents: Dict[str, List[str]] = {step.step_id: [] for step in plan.steps}

        for step in plan.steps:
            seen_deps: set[str] = set()
            for dep_id in step.depends_on:
                if dep_id == step.step_id:
                    raise WorkflowValidationError(
                        f"Self-dependency detected on step '{step.step_id}'."
                    )
                if dep_id not in step_map:
                    raise WorkflowValidationError(
                        f"Step '{step.step_id}' depends on missing step '{dep_id}'."
                    )
                if dep_id in seen_deps:
                    continue
                seen_deps.add(dep_id)
                in_degree[step.step_id] += 1
                dependents[dep_id].append(step.step_id)

        queue: deque[str] = deque(
            step.step_id for step in plan.steps if in_degree[step.step_id] == 0
        )
        ordered: List[WorkflowStep] = []

        while queue:
            current_id = queue.popleft()
            ordered.append(step_map[current_id])
            for next_id in dependents[current_id]:
                in_degree[next_id] -= 1
                if in_degree[next_id] == 0:
                    queue.append(next_id)

        if len(ordered) != len(plan.steps):
            cyclic_nodes = sorted(
                step_id for step_id, deg in in_degree.items() if deg > 0
            )
            raise WorkflowValidationError(
                f"Cyclic workflow dependency detected involving steps: {cyclic_nodes}."
            )

        return ordered
