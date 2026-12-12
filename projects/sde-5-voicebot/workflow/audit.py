"""Structured step-level audit logger for workflow execution."""

from dataclasses import asdict, dataclass
import threading
from typing import Any, Callable, Dict, List, Optional

from workflow.schemas import WorkflowValidationError


ClockMs = Callable[[], int]

_SENSITIVE_KEYS = frozenset(
    {"api_key", "apikey", "token", "secret", "password", "authorization", "raw_audio"}
)


def _sanitize_value(value: Any) -> Any:
    if isinstance(value, dict):
        sanitized: Dict[str, Any] = {}
        for k, v in value.items():
            key_str = str(k)
            if key_str.lower() in _SENSITIVE_KEYS:
                sanitized[key_str] = "[REDACTED]"
            else:
                sanitized[key_str] = _sanitize_value(v)
        return sanitized
    if isinstance(value, (list, tuple)):
        return [_sanitize_value(item) for item in value]
    if isinstance(value, bytes):
        return f"<bytes:{len(value)}>"
    return value


@dataclass(frozen=True)
class AuditEvent:
    """Immutable structured audit record for workflow lifecycle and tool events."""

    event_id: str
    sequence_number: int
    timestamp_ms: int
    workflow_id: str
    event_type: str
    outcome: str
    step_id: Optional[str] = None
    actor: str = "system"
    details: Dict[str, Any] = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        if not self.event_id or not self.workflow_id or not self.event_type:
            raise WorkflowValidationError("AuditEvent requires event_id, workflow_id, event_type.")
        sanitized = _sanitize_value(self.details or {})
        object.__setattr__(self, "details", sanitized)

    def to_dict(self) -> Dict[str, Any]:
        """Serialize audit event to a JSON-compatible dictionary."""
        return asdict(self)


class AuditLogger:
    """Thread-safe append-only structured audit trail."""

    def __init__(self, clock_ms: Optional[ClockMs] = None) -> None:
        self._lock = threading.Lock()
        self._events: List[AuditEvent] = []
        self._seq = 0
        self._clock_ms = clock_ms or (lambda: self._seq * 10)

    def record(
        self,
        workflow_id: str,
        event_type: str,
        outcome: str = "ok",
        step_id: Optional[str] = None,
        actor: str = "system",
        details: Optional[Dict[str, Any]] = None,
    ) -> AuditEvent:
        """Append a structured audit event and return it."""
        with self._lock:
            self._seq += 1
            timestamp_ms = int(self._clock_ms())
            event = AuditEvent(
                event_id=f"audit-{self._seq:06d}",
                sequence_number=self._seq,
                timestamp_ms=timestamp_ms,
                workflow_id=workflow_id,
                event_type=event_type,
                outcome=outcome,
                step_id=step_id,
                actor=actor,
                details=details or {},
            )
            self._events.append(event)
            return event

    def get_events(
        self,
        workflow_id: Optional[str] = None,
        event_type: Optional[str] = None,
    ) -> List[AuditEvent]:
        """Return recorded audit events filtered optionally by workflow_id or event_type."""
        with self._lock:
            events = list(self._events)
        if workflow_id is not None:
            events = [ev for ev in events if ev.workflow_id == workflow_id]
        if event_type is not None:
            events = [ev for ev in events if ev.event_type == event_type]
        return events

    def export_dicts(self, workflow_id: Optional[str] = None) -> List[Dict[str, Any]]:
        """Return serialized dictionaries for audit events."""
        return [ev.to_dict() for ev in self.get_events(workflow_id=workflow_id)]
