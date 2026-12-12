"""Progress event contracts and emitter aligned with frontend workflow updates."""

from dataclasses import asdict, dataclass
import threading
from typing import Any, Callable, Dict, List, Optional

from workflow.schemas import StepStatus, WorkflowState


ClockMs = Callable[[], int]
ProgressListener = Callable[["ProgressEvent"], None]


@dataclass(frozen=True)
class ProgressEvent:
    """Structured progress update for workflow and step status tracking."""

    event_id: str
    sequence_number: int
    timestamp_ms: int
    workflow_id: str
    workflow_state: WorkflowState
    completed_steps: int
    total_steps: int
    message: str
    step_id: Optional[str] = None
    step_status: Optional[StepStatus] = None

    def to_dict(self) -> Dict[str, Any]:
        """Serialize progress event to a JSON-compatible dictionary."""
        data = asdict(self)
        data["workflow_state"] = self.workflow_state.value
        if self.step_status is not None:
            data["step_status"] = self.step_status.value
        return data

    def to_frontend_step(self, title: str, description: str) -> Dict[str, Any]:
        """Project step status into frontend `WorkflowStep` contract."""
        status_val = self.step_status.value if self.step_status else StepStatus.PENDING.value
        if status_val == StepStatus.CANCELLED.value:
            status_val = StepStatus.FAILED.value
        return {
            "id": self.step_id or self.workflow_id,
            "title": title,
            "description": description,
            "status": status_val,
            "updatedAtMs": self.timestamp_ms,
        }


class ProgressTracker:
    """Thread-safe progress event emitter and history store."""

    def __init__(self, clock_ms: Optional[ClockMs] = None) -> None:
        self._lock = threading.Lock()
        self._events: List[ProgressEvent] = []
        self._listeners: List[ProgressListener] = []
        self._seq = 0
        self._clock_ms = clock_ms or (lambda: self._seq * 10)

    def subscribe(self, listener: ProgressListener) -> Callable[[], None]:
        """Register a listener for real-time progress events; returns unsubscribe fn."""
        with self._lock:
            self._listeners.append(listener)

        def _unsubscribe() -> None:
            with self._lock:
                if listener in self._listeners:
                    self._listeners.remove(listener)

        return _unsubscribe

    def emit(
        self,
        workflow_id: str,
        workflow_state: WorkflowState,
        completed_steps: int,
        total_steps: int,
        message: str,
        step_id: Optional[str] = None,
        step_status: Optional[StepStatus] = None,
    ) -> ProgressEvent:
        """Emit a progress event and notify subscribers."""
        with self._lock:
            self._seq += 1
            event = ProgressEvent(
                event_id=f"prog-{self._seq:06d}",
                sequence_number=self._seq,
                timestamp_ms=int(self._clock_ms()),
                workflow_id=workflow_id,
                workflow_state=workflow_state,
                completed_steps=completed_steps,
                total_steps=total_steps,
                message=message,
                step_id=step_id,
                step_status=step_status,
            )
            self._events.append(event)
            listeners = list(self._listeners)

        for listener in listeners:
            listener(event)
        return event

    def get_events(self, workflow_id: Optional[str] = None) -> List[ProgressEvent]:
        """Return emitted progress events, optionally filtered by workflow_id."""
        with self._lock:
            events = list(self._events)
        if workflow_id is not None:
            events = [ev for ev in events if ev.workflow_id == workflow_id]
        return events

    def export_dicts(self, workflow_id: Optional[str] = None) -> List[Dict[str, Any]]:
        """Return serialized dictionaries for progress events."""
        return [ev.to_dict() for ev in self.get_events(workflow_id=workflow_id)]
