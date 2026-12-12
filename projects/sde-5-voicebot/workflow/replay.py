"""Deterministic workflow replay recorder and verifier."""

from dataclasses import asdict, dataclass
import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

from workflow.executor import WorkflowEngine
from workflow.mock_tools import register_default_mock_tools
from workflow.schemas import (
    ReplayError,
    WorkflowPlan,
    WorkflowResult,
    WorkflowState,
    WorkflowStep,
)
from workflow.tool_registry import ToolRegistry


class DeterministicClock:
    """Thread-safe deterministic millisecond clock for repeatable replay runs."""

    def __init__(self, start_ms: int = 1_700_000_000_000, step_ms: int = 100) -> None:
        self._now = int(start_ms)
        self._step_ms = int(step_ms)

    def now_ms(self) -> int:
        """Return current deterministic timestamp and advance by step_ms."""
        current = self._now
        self._now += self._step_ms
        return current

    def peek_ms(self) -> int:
        """Return current timestamp without advancing."""
        return self._now

    def advance(self, delta_ms: int) -> int:
        """Advance clock manually by delta_ms."""
        self._now += int(delta_ms)
        return self._now


@dataclass(frozen=True)
class ReplayApprovalDecision:
    """Recorded approval decision applied during replay."""

    step_id: str
    decision: str  # "approved" | "rejected"
    actor: str = "user"
    reason: str = ""
    advance_clock_ms: int = 0


@dataclass(frozen=True)
class ReplayRecord:
    """Complete deterministic replay fixture for a workflow run."""

    fixture_version: str
    workflow_id: str
    name: str
    session_id: str
    granted_scopes: Tuple[str, ...]
    clock_start_ms: int
    clock_step_ms: int
    steps: Tuple[Dict[str, Any], ...]
    approval_decisions: Tuple[ReplayApprovalDecision, ...]
    expected_final_state: str
    expected_step_outcomes: Dict[str, Dict[str, Any]]
    expected_outputs: Dict[str, Any]
    expected_audit_event_types: Tuple[str, ...]
    recorded_timestamps_ms: Tuple[int, ...]

    def to_dict(self) -> Dict[str, Any]:
        """Serialize ReplayRecord to a JSON-compatible dictionary."""
        return {
            "fixture_version": self.fixture_version,
            "workflow_id": self.workflow_id,
            "name": self.name,
            "session_id": self.session_id,
            "granted_scopes": list(self.granted_scopes),
            "clock_start_ms": self.clock_start_ms,
            "clock_step_ms": self.clock_step_ms,
            "steps": list(self.steps),
            "approval_decisions": [asdict(d) for d in self.approval_decisions],
            "expected_final_state": self.expected_final_state,
            "expected_step_outcomes": self.expected_step_outcomes,
            "expected_outputs": self.expected_outputs,
            "expected_audit_event_types": list(self.expected_audit_event_types),
            "recorded_timestamps_ms": list(self.recorded_timestamps_ms),
        }

    def save_json(self, path: Union[str, Path]) -> None:
        """Write deterministic replay fixture to disk as formatted JSON."""
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(self.to_dict(), indent=2, sort_keys=True) + "\n", encoding="utf-8")

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ReplayRecord":
        """Reconstruct a ReplayRecord from a JSON-loaded dictionary."""
        decisions = tuple(
            ReplayApprovalDecision(**item) for item in data.get("approval_decisions", [])
        )
        return cls(
            fixture_version=data["fixture_version"],
            workflow_id=data["workflow_id"],
            name=data["name"],
            session_id=data["session_id"],
            granted_scopes=tuple(data["granted_scopes"]),
            clock_start_ms=int(data["clock_start_ms"]),
            clock_step_ms=int(data["clock_step_ms"]),
            steps=tuple(data["steps"]),
            approval_decisions=decisions,
            expected_final_state=data["expected_final_state"],
            expected_step_outcomes=dict(data["expected_step_outcomes"]),
            expected_outputs=dict(data["expected_outputs"]),
            expected_audit_event_types=tuple(data["expected_audit_event_types"]),
            recorded_timestamps_ms=tuple(int(t) for t in data["recorded_timestamps_ms"]),
        )

    @classmethod
    def load_json(cls, path: Union[str, Path]) -> "ReplayRecord":
        """Load a ReplayRecord from a JSON fixture file."""
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls.from_dict(raw)

    def to_plan(self) -> WorkflowPlan:
        """Rebuild the exact WorkflowPlan represented by this replay record."""
        steps = tuple(
            WorkflowStep(
                step_id=s["step_id"],
                title=s["title"],
                tool_id=s["tool_id"],
                arguments=dict(s.get("arguments", {})),
                depends_on=tuple(s.get("depends_on", ())),
                idempotency_key=s.get("idempotency_key"),
                description=s.get("description", ""),
                requires_approval=s.get("requires_approval"),
                timeout_seconds=s.get("timeout_seconds"),
                max_retries=int(s.get("max_retries", 0)),
                permission_scopes=tuple(s.get("permission_scopes", ())),
                target_resource=s.get("target_resource", "mock://local"),
            )
            for s in self.steps
        )
        return WorkflowPlan(
            workflow_id=self.workflow_id,
            name=self.name,
            steps=steps,
            session_id=self.session_id,
            granted_scopes=self.granted_scopes,
            created_at_ms=self.clock_start_ms,
        )


class WorkflowRecorder:
    """Executes a plan deterministically and captures a ReplayRecord."""

    def record(
        self,
        plan: WorkflowPlan,
        approval_decisions: Sequence[ReplayApprovalDecision] = (),
        clock_start_ms: int = 1_700_000_000_000,
        clock_step_ms: int = 100,
        approval_ttl_ms: int = 120_000,
    ) -> ReplayRecord:
        """Run plan with deterministic clock and return captured ReplayRecord."""
        clock = DeterministicClock(start_ms=clock_start_ms, step_ms=clock_step_ms)
        registry = register_default_mock_tools(ToolRegistry())
        engine = WorkflowEngine(
            registry=registry,
            clock_ms=clock.now_ms,
            approval_ttl_ms=approval_ttl_ms,
        )

        result = _execute_with_decisions(engine, plan, approval_decisions, clock)

        step_dicts = tuple(
            {
                "step_id": s.step_id,
                "title": s.title,
                "tool_id": s.tool_id,
                "arguments": dict(s.arguments),
                "depends_on": list(s.depends_on),
                "idempotency_key": s.idempotency_key,
                "description": s.description,
                "requires_approval": s.requires_approval,
                "timeout_seconds": s.timeout_seconds,
                "max_retries": s.max_retries,
                "permission_scopes": list(s.permission_scopes),
                "target_resource": s.target_resource,
            }
            for s in plan.steps
        )
        expected_outcomes = {
            sid: {
                "tool_id": res.tool_id,
                "status": res.status.value,
                "error_code": res.error_code,
            }
            for sid, res in result.step_results.items()
        }
        audit_types = tuple(ev["event_type"] for ev in result.audit_events)
        timestamps = tuple(int(ev["timestamp_ms"]) for ev in result.audit_events)

        return ReplayRecord(
            fixture_version="1.0",
            workflow_id=plan.workflow_id,
            name=plan.name,
            session_id=plan.session_id,
            granted_scopes=tuple(plan.granted_scopes),
            clock_start_ms=clock_start_ms,
            clock_step_ms=clock_step_ms,
            steps=step_dicts,
            approval_decisions=tuple(approval_decisions),
            expected_final_state=result.final_state.value,
            expected_step_outcomes=expected_outcomes,
            expected_outputs=dict(result.outputs),
            expected_audit_event_types=audit_types,
            recorded_timestamps_ms=timestamps,
        )


class DeterministicReplayer:
    """Replays a ReplayRecord and verifies identical deterministic outcomes."""

    def replay(
        self,
        record: ReplayRecord,
        registry: Optional[ToolRegistry] = None,
        approval_ttl_ms: int = 120_000,
    ) -> WorkflowResult:
        """Replay record in a clean WorkflowEngine and assert exact equivalence."""
        clock = DeterministicClock(
            start_ms=record.clock_start_ms,
            step_ms=record.clock_step_ms,
        )
        tool_registry = registry or register_default_mock_tools(ToolRegistry())
        engine = WorkflowEngine(
            registry=tool_registry,
            clock_ms=clock.now_ms,
            approval_ttl_ms=approval_ttl_ms,
        )
        plan = record.to_plan()
        result = _execute_with_decisions(engine, plan, record.approval_decisions, clock)

        if result.final_state.value != record.expected_final_state:
            raise ReplayError(
                f"Replay final_state mismatch: expected '{record.expected_final_state}', "
                f"got '{result.final_state.value}'."
            )

        actual_outcomes = {
            sid: {
                "tool_id": res.tool_id,
                "status": res.status.value,
                "error_code": res.error_code,
            }
            for sid, res in result.step_results.items()
        }
        if actual_outcomes != record.expected_step_outcomes:
            raise ReplayError(
                f"Replay step outcomes mismatch: expected {record.expected_step_outcomes}, "
                f"got {actual_outcomes}."
            )

        if result.outputs != record.expected_outputs:
            raise ReplayError(
                f"Replay outputs mismatch: expected {record.expected_outputs}, got {result.outputs}."
            )

        actual_audit_types = tuple(ev["event_type"] for ev in result.audit_events)
        if actual_audit_types != record.expected_audit_event_types:
            raise ReplayError(
                f"Replay audit trail mismatch: expected {record.expected_audit_event_types}, "
                f"got {actual_audit_types}."
            )

        actual_timestamps = tuple(int(ev["timestamp_ms"]) for ev in result.audit_events)
        if actual_timestamps != record.recorded_timestamps_ms:
            raise ReplayError(
                f"Replay timestamp mismatch: expected {record.recorded_timestamps_ms}, "
                f"got {actual_timestamps}."
            )

        return result


def _execute_with_decisions(
    engine: WorkflowEngine,
    plan: WorkflowPlan,
    approval_decisions: Sequence[ReplayApprovalDecision],
    clock: DeterministicClock,
) -> WorkflowResult:
    decision_map = {d.step_id: d for d in approval_decisions}
    result = engine.run(plan)
    while result.final_state == WorkflowState.AWAITING_APPROVAL and result.pending_approval_id:
        req = engine.approval_manager.get_request(result.pending_approval_id)
        decision = decision_map.get(req.step_id)
        if decision is None:
            break
        if decision.advance_clock_ms > 0:
            clock.advance(decision.advance_clock_ms)
        result = engine.submit_approval_decision(
            approval_id=req.approval_id,
            decision=decision.decision,
            actor=decision.actor,
            reason=decision.reason,
        )
    return result
