"""Checkpoint persistence and integrity verification for workflow pause/resume/recovery."""

from dataclasses import asdict, dataclass
import hashlib
import json
import threading
from typing import Any, Callable, Dict, List, Optional, Tuple

from workflow.audit import AuditLogger
from workflow.schemas import (
    CheckpointError,
    StepResult,
    StepStatus,
    WorkflowState,
)


ClockMs = Callable[[], int]


@dataclass(frozen=True)
class WorkflowCheckpoint:
    """Integrity-checked snapshot of workflow execution state."""

    checkpoint_id: str
    sequence_number: int
    workflow_id: str
    state: WorkflowState
    ordered_step_ids: Tuple[str, ...]
    completed_step_ids: Tuple[str, ...]
    step_results: Dict[str, Dict[str, Any]]
    executed_idempotency_keys: Dict[str, str]
    failed_step_id: Optional[str]
    created_at_ms: int
    checksum: str

    def compute_expected_checksum(self) -> str:
        """Compute deterministic SHA-256 checksum for checkpoint integrity verification."""
        payload = {
            "checkpoint_id": self.checkpoint_id,
            "sequence_number": self.sequence_number,
            "workflow_id": self.workflow_id,
            "state": self.state.value,
            "ordered_step_ids": list(self.ordered_step_ids),
            "completed_step_ids": list(self.completed_step_ids),
            "step_results": self.step_results,
            "executed_idempotency_keys": self.executed_idempotency_keys,
            "failed_step_id": self.failed_step_id,
            "created_at_ms": self.created_at_ms,
        }
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def verify_integrity(self) -> None:
        """Raise CheckpointError if checkpoint contents do not match checksum."""
        expected = self.compute_expected_checksum()
        if self.checksum != expected:
            raise CheckpointError(
                f"Checkpoint '{self.checkpoint_id}' failed integrity verification."
            )


def _serialize_step_result(result: StepResult) -> Dict[str, Any]:
    data = asdict(result)
    data["status"] = result.status.value
    return data


def deserialize_step_result(data: Dict[str, Any]) -> StepResult:
    """Reconstruct a StepResult from serialized checkpoint data."""
    return StepResult(
        step_id=data["step_id"],
        tool_id=data["tool_id"],
        status=StepStatus(data["status"]),
        idempotency_key=data["idempotency_key"],
        attempts=data.get("attempts", 0),
        output=data.get("output"),
        error_code=data.get("error_code"),
        error_message=data.get("error_message"),
        started_at_ms=data.get("started_at_ms"),
        completed_at_ms=data.get("completed_at_ms"),
    )


class CheckpointManager:
    """Thread-safe in-memory checkpoint store with SHA-256 verification."""

    def __init__(
        self,
        audit_logger: Optional[AuditLogger] = None,
        clock_ms: Optional[ClockMs] = None,
    ) -> None:
        self._lock = threading.Lock()
        self._audit = audit_logger
        self._seq = 0
        self._clock_ms = clock_ms or (lambda: self._seq * 10)
        self._checkpoints: Dict[str, List[WorkflowCheckpoint]] = {}

    def save(
        self,
        workflow_id: str,
        state: WorkflowState,
        ordered_step_ids: Tuple[str, ...],
        step_results: Dict[str, StepResult],
        executed_idempotency_keys: Dict[str, str],
        failed_step_id: Optional[str] = None,
    ) -> WorkflowCheckpoint:
        """Create and store a verified WorkflowCheckpoint."""
        with self._lock:
            self._seq += 1
            seq = self._seq
            now_ms = int(self._clock_ms())
            completed_ids = tuple(
                sid
                for sid in ordered_step_ids
                if sid in step_results and step_results[sid].status == StepStatus.COMPLETED
            )
            serialized_results = {
                sid: _serialize_step_result(res) for sid, res in step_results.items()
            }
            draft = WorkflowCheckpoint(
                checkpoint_id=f"ckpt-{workflow_id}-{seq:04d}",
                sequence_number=seq,
                workflow_id=workflow_id,
                state=state,
                ordered_step_ids=tuple(ordered_step_ids),
                completed_step_ids=completed_ids,
                step_results=serialized_results,
                executed_idempotency_keys=dict(executed_idempotency_keys),
                failed_step_id=failed_step_id,
                created_at_ms=now_ms,
                checksum="",
            )
            checksum = draft.compute_expected_checksum()
            checkpoint = WorkflowCheckpoint(
                checkpoint_id=draft.checkpoint_id,
                sequence_number=draft.sequence_number,
                workflow_id=draft.workflow_id,
                state=draft.state,
                ordered_step_ids=draft.ordered_step_ids,
                completed_step_ids=draft.completed_step_ids,
                step_results=draft.step_results,
                executed_idempotency_keys=draft.executed_idempotency_keys,
                failed_step_id=draft.failed_step_id,
                created_at_ms=draft.created_at_ms,
                checksum=checksum,
            )
            self._checkpoints.setdefault(workflow_id, []).append(checkpoint)

        if self._audit is not None:
            self._audit.record(
                workflow_id=workflow_id,
                step_id=failed_step_id,
                event_type="checkpoint_created",
                outcome="ok",
                details={
                    "checkpoint_id": checkpoint.checkpoint_id,
                    "state": state.value,
                    "completed_steps": list(completed_ids),
                },
            )
        return checkpoint

    def has_checkpoint(self, workflow_id: str) -> bool:
        """Return True if at least one checkpoint exists for workflow_id."""
        with self._lock:
            return bool(self._checkpoints.get(workflow_id))

    def load(self, workflow_id: str) -> WorkflowCheckpoint:
        """Load and verify the latest checkpoint for workflow_id."""
        with self._lock:
            history = self._checkpoints.get(workflow_id)
            if not history:
                raise CheckpointError(
                    f"No checkpoint found for workflow '{workflow_id}'."
                )
            checkpoint = history[-1]
        checkpoint.verify_integrity()
        return checkpoint

    def list_checkpoints(self, workflow_id: str) -> List[WorkflowCheckpoint]:
        """Return all checkpoints recorded for workflow_id."""
        with self._lock:
            return list(self._checkpoints.get(workflow_id, ()))

    def replace_latest_for_test(
        self, workflow_id: str, tampered_checkpoint: WorkflowCheckpoint
    ) -> None:
        """Replace the latest checkpoint (used to test integrity detection)."""
        with self._lock:
            history = self._checkpoints.get(workflow_id)
            if not history:
                raise CheckpointError(f"No checkpoint for '{workflow_id}'.")
            history[-1] = tampered_checkpoint
