"""Canonical schemas and typed contracts for W4 Agentic Workflow.

All workflow contracts (WorkflowPlan, WorkflowStep, ToolSpec, ApprovalRequest,
WorkflowResult, WorkflowProposal) are defined exactly once in this module.
"""

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, Mapping, Optional, Sequence, Tuple


class WorkflowError(Exception):
    """Base exception for all workflow errors."""

    def __init__(self, message: str, error_code: str = "WORKFLOW_ERROR") -> None:
        super().__init__(message)
        self.error_code = error_code


class WorkflowValidationError(WorkflowError):
    """Raised when a workflow plan, step, or proposal fails validation."""

    def __init__(self, message: str, error_code: str = "VALIDATION_ERROR") -> None:
        super().__init__(message, error_code=error_code)


class StateTransitionError(WorkflowError):
    """Raised when an illegal workflow state transition is attempted."""

    def __init__(self, message: str, error_code: str = "ILLEGAL_STATE_TRANSITION") -> None:
        super().__init__(message, error_code=error_code)


class ToolRegistryError(WorkflowError):
    """Raised when a tool is unknown, unregistered, or improperly configured."""

    def __init__(self, message: str, error_code: str = "TOOL_REGISTRY_ERROR") -> None:
        super().__init__(message, error_code=error_code)


class PolicyViolationError(WorkflowError):
    """Raised when a plan, tool call, or argument violates security/policy rules."""

    def __init__(self, message: str, error_code: str = "POLICY_VIOLATION") -> None:
        super().__init__(message, error_code=error_code)


class ApprovalError(WorkflowError):
    """Raised for invalid, rejected, expired, or duplicate approval operations."""

    def __init__(self, message: str, error_code: str = "APPROVAL_ERROR") -> None:
        super().__init__(message, error_code=error_code)


class WorkflowExecutionError(WorkflowError):
    """Raised when step or workflow execution fails or times out."""

    def __init__(self, message: str, error_code: str = "EXECUTION_ERROR") -> None:
        super().__init__(message, error_code=error_code)


class IdempotencyError(WorkflowError):
    """Raised when an idempotency key conflict or duplicate submission occurs."""

    def __init__(self, message: str, error_code: str = "IDEMPOTENCY_VIOLATION") -> None:
        super().__init__(message, error_code=error_code)


class CheckpointError(WorkflowError):
    """Raised when checkpoint storage, verification, or recovery fails."""

    def __init__(self, message: str, error_code: str = "CHECKPOINT_ERROR") -> None:
        super().__init__(message, error_code=error_code)


class ReplayError(WorkflowError):
    """Raised when deterministic workflow replay fails or diverges."""

    def __init__(self, message: str, error_code: str = "REPLAY_ERROR") -> None:
        super().__init__(message, error_code=error_code)


class WorkflowState(str, Enum):
    """Legal workflow lifecycle states."""

    DRAFT = "draft"
    AWAITING_APPROVAL = "awaiting_approval"
    RUNNING = "running"
    PAUSED = "paused"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class StepStatus(str, Enum):
    """Step execution statuses aligned with frontend WorkflowStageStatus."""

    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    AWAITING_APPROVAL = "awaiting_approval"
    COMPLETED = "completed"
    REJECTED = "rejected"
    FAILED = "failed"
    TIMED_OUT = "timed_out"
    CANCELLED = "cancelled"


class RiskLevel(str, Enum):
    """Risk classification for tools and approval requests."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class ApprovalStatus(str, Enum):
    """Approval request decision states."""

    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXPIRED = "expired"


def _require_non_empty_str(value: Any, field_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise WorkflowValidationError(f"{field_name} must be a non-empty string.")
    return value.strip()


def _require_non_negative_int(value: Any, field_name: str) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise WorkflowValidationError(f"{field_name} must be a non-negative integer.")
    return value


def _normalize_str_tuple(values: Sequence[str], field_name: str) -> Tuple[str, ...]:
    if isinstance(values, (str, bytes)) or not isinstance(values, Sequence):
        raise WorkflowValidationError(f"{field_name} must be a sequence of strings.")
    normalized = []
    for item in values:
        normalized.append(_require_non_empty_str(item, f"{field_name} item"))
    return tuple(normalized)


@dataclass(frozen=True)
class ArgRule:
    """Validation rule for a single tool argument."""

    arg_type: str
    required: bool = True
    min_length: Optional[int] = None
    max_length: Optional[int] = None
    min_value: Optional[float] = None
    max_value: Optional[float] = None
    allowed_values: Optional[Tuple[Any, ...]] = None
    pattern: Optional[str] = None

    def __post_init__(self) -> None:
        if self.arg_type not in ("str", "int", "float", "bool"):
            raise WorkflowValidationError(
                f"Unsupported arg_type '{self.arg_type}'."
            )
        if not isinstance(self.required, bool):
            raise WorkflowValidationError("ArgRule.required must be a bool.")


@dataclass(frozen=True)
class ToolSpec:
    """Allow-listed specification for a workflow tool."""

    tool_id: str
    name: str
    description: str
    required_scopes: Tuple[str, ...] = ()
    arg_schema: Mapping[str, ArgRule] = field(default_factory=dict)
    is_consequential: bool = False
    is_idempotent: bool = True
    risk_level: RiskLevel = RiskLevel.LOW
    reversible: bool = True
    default_timeout_seconds: float = 2.0
    allowed_in_mock_mode: bool = True

    def __post_init__(self) -> None:
        object.__setattr__(self, "tool_id", _require_non_empty_str(self.tool_id, "tool_id"))
        object.__setattr__(self, "name", _require_non_empty_str(self.name, "name"))
        object.__setattr__(
            self, "description", _require_non_empty_str(self.description, "description")
        )
        object.__setattr__(
            self,
            "required_scopes",
            _normalize_str_tuple(self.required_scopes, "required_scopes"),
        )
        if not isinstance(self.arg_schema, Mapping):
            raise WorkflowValidationError("arg_schema must be a mapping.")
        for key, rule in self.arg_schema.items():
            _require_non_empty_str(key, "arg_schema key")
            if not isinstance(rule, ArgRule):
                raise WorkflowValidationError(f"arg_schema['{key}'] must be an ArgRule.")
        if not isinstance(self.is_consequential, bool):
            raise WorkflowValidationError("is_consequential must be a bool.")
        if not isinstance(self.is_idempotent, bool):
            raise WorkflowValidationError("is_idempotent must be a bool.")
        if not isinstance(self.risk_level, RiskLevel):
            object.__setattr__(self, "risk_level", RiskLevel(self.risk_level))
        if not isinstance(self.reversible, bool):
            raise WorkflowValidationError("reversible must be a bool.")
        if (
            not isinstance(self.default_timeout_seconds, (int, float))
            or isinstance(self.default_timeout_seconds, bool)
            or self.default_timeout_seconds <= 0
        ):
            raise WorkflowValidationError("default_timeout_seconds must be a positive number.")
        if not isinstance(self.allowed_in_mock_mode, bool):
            raise WorkflowValidationError("allowed_in_mock_mode must be a bool.")


@dataclass
class WorkflowStep:
    """Single step within a WorkflowPlan."""

    step_id: str
    title: str
    tool_id: str
    arguments: Dict[str, Any] = field(default_factory=dict)
    depends_on: Sequence[str] = ()
    idempotency_key: Optional[str] = None
    description: str = ""
    requires_approval: Optional[bool] = None
    timeout_seconds: Optional[float] = None
    max_retries: int = 0
    permission_scopes: Sequence[str] = ()
    target_resource: str = "mock://local"

    def __post_init__(self) -> None:
        self.step_id = _require_non_empty_str(self.step_id, "step_id")
        self.title = _require_non_empty_str(self.title, "title")
        self.tool_id = _require_non_empty_str(self.tool_id, "tool_id")
        if not isinstance(self.arguments, dict):
            raise WorkflowValidationError("arguments must be a dict.")
        self.arguments = dict(self.arguments)
        self.depends_on = _normalize_str_tuple(tuple(self.depends_on), "depends_on")
        if self.idempotency_key is not None:
            self.idempotency_key = _require_non_empty_str(
                self.idempotency_key, "idempotency_key"
            )
        if not isinstance(self.description, str):
            raise WorkflowValidationError("description must be a string.")
        if self.requires_approval is not None and not isinstance(self.requires_approval, bool):
            raise WorkflowValidationError("requires_approval must be a bool or None.")
        if self.timeout_seconds is not None:
            if (
                not isinstance(self.timeout_seconds, (int, float))
                or isinstance(self.timeout_seconds, bool)
                or self.timeout_seconds <= 0
            ):
                raise WorkflowValidationError("timeout_seconds must be a positive number.")
            self.timeout_seconds = float(self.timeout_seconds)
        self.max_retries = _require_non_negative_int(self.max_retries, "max_retries")
        self.permission_scopes = _normalize_str_tuple(
            tuple(self.permission_scopes), "permission_scopes"
        )
        self.target_resource = _require_non_empty_str(self.target_resource, "target_resource")


@dataclass
class WorkflowPlan:
    """Typed, validated plan of workflow steps to execute."""

    workflow_id: str
    name: str
    steps: Sequence[WorkflowStep]
    session_id: str = "default"
    granted_scopes: Sequence[str] = ()
    proposal_id: Optional[str] = None
    created_at_ms: int = 0
    metadata: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.workflow_id = _require_non_empty_str(self.workflow_id, "workflow_id")
        self.name = _require_non_empty_str(self.name, "name")
        if isinstance(self.steps, (str, bytes)) or not isinstance(self.steps, Sequence):
            raise WorkflowValidationError("steps must be a sequence of WorkflowStep.")
        if not self.steps:
            raise WorkflowValidationError("WorkflowPlan must contain at least one step.")
        for step in self.steps:
            if not isinstance(step, WorkflowStep):
                raise WorkflowValidationError("All steps must be WorkflowStep instances.")
            if step.idempotency_key is None:
                step.idempotency_key = f"{self.workflow_id}:{step.step_id}"
        self.steps = tuple(self.steps)
        self.session_id = _require_non_empty_str(self.session_id, "session_id")
        self.granted_scopes = _normalize_str_tuple(
            tuple(self.granted_scopes), "granted_scopes"
        )
        if self.proposal_id is not None:
            self.proposal_id = _require_non_empty_str(self.proposal_id, "proposal_id")
        self.created_at_ms = _require_non_negative_int(self.created_at_ms, "created_at_ms")
        if not isinstance(self.metadata, dict):
            raise WorkflowValidationError("metadata must be a dict.")
        self.metadata = dict(self.metadata)


@dataclass
class WorkflowProposal:
    """Proposed workflow produced from transcript and context reasoning."""

    proposal_id: str
    session_id: str
    source_transcript: str
    intent: str
    suggested_steps: Sequence[WorkflowStep]
    confidence: float
    grounded_item_ids: Sequence[str] = ()
    requires_confirmation: bool = True
    created_at_ms: int = 0

    def __post_init__(self) -> None:
        self.proposal_id = _require_non_empty_str(self.proposal_id, "proposal_id")
        self.session_id = _require_non_empty_str(self.session_id, "session_id")
        self.source_transcript = _require_non_empty_str(
            self.source_transcript, "source_transcript"
        )
        self.intent = _require_non_empty_str(self.intent, "intent")
        if not self.suggested_steps:
            raise WorkflowValidationError("WorkflowProposal must include suggested_steps.")
        for step in self.suggested_steps:
            if not isinstance(step, WorkflowStep):
                raise WorkflowValidationError(
                    "All suggested_steps must be WorkflowStep instances."
                )
        self.suggested_steps = tuple(self.suggested_steps)
        if (
            not isinstance(self.confidence, (int, float))
            or isinstance(self.confidence, bool)
            or not (0.0 <= float(self.confidence) <= 1.0)
        ):
            raise WorkflowValidationError("confidence must be between 0.0 and 1.0.")
        self.confidence = float(self.confidence)
        self.grounded_item_ids = _normalize_str_tuple(
            tuple(self.grounded_item_ids), "grounded_item_ids"
        )
        if not isinstance(self.requires_confirmation, bool):
            raise WorkflowValidationError("requires_confirmation must be a bool.")
        self.created_at_ms = _require_non_negative_int(self.created_at_ms, "created_at_ms")

    def to_plan(
        self,
        workflow_id: str,
        granted_scopes: Sequence[str] = (),
        name: Optional[str] = None,
    ) -> WorkflowPlan:
        """Convert this reasoning proposal into a WorkflowPlan."""
        return WorkflowPlan(
            workflow_id=workflow_id,
            name=name or f"Workflow for {self.intent}",
            steps=self.suggested_steps,
            session_id=self.session_id,
            granted_scopes=tuple(granted_scopes),
            proposal_id=self.proposal_id,
            created_at_ms=self.created_at_ms,
            metadata={
                "intent": self.intent,
                "confidence": self.confidence,
                "grounded_item_ids": list(self.grounded_item_ids),
            },
        )


@dataclass
class ApprovalRequest:
    """Explicit human-in-the-loop approval request for a consequential step."""

    approval_id: str
    workflow_id: str
    step_id: str
    action_name: str
    summary: str
    target_resource: str
    risk_level: RiskLevel
    risk_reasons: Sequence[str]
    reversible: bool
    created_at_ms: int
    expires_at_ms: int
    status: ApprovalStatus = ApprovalStatus.PENDING
    decided_at_ms: Optional[int] = None
    decided_by: Optional[str] = None
    decision_reason: Optional[str] = None

    def __post_init__(self) -> None:
        self.approval_id = _require_non_empty_str(self.approval_id, "approval_id")
        self.workflow_id = _require_non_empty_str(self.workflow_id, "workflow_id")
        self.step_id = _require_non_empty_str(self.step_id, "step_id")
        self.action_name = _require_non_empty_str(self.action_name, "action_name")
        self.summary = _require_non_empty_str(self.summary, "summary")
        self.target_resource = _require_non_empty_str(self.target_resource, "target_resource")
        if not isinstance(self.risk_level, RiskLevel):
            self.risk_level = RiskLevel(self.risk_level)
        self.risk_reasons = _normalize_str_tuple(tuple(self.risk_reasons), "risk_reasons")
        if not isinstance(self.reversible, bool):
            raise WorkflowValidationError("reversible must be a bool.")
        self.created_at_ms = _require_non_negative_int(self.created_at_ms, "created_at_ms")
        self.expires_at_ms = _require_non_negative_int(self.expires_at_ms, "expires_at_ms")
        if self.expires_at_ms <= self.created_at_ms:
            raise WorkflowValidationError("expires_at_ms must be greater than created_at_ms.")
        if not isinstance(self.status, ApprovalStatus):
            self.status = ApprovalStatus(self.status)


@dataclass
class StepResult:
    """Execution outcome for an individual workflow step."""

    step_id: str
    tool_id: str
    status: StepStatus
    idempotency_key: str
    attempts: int = 0
    output: Optional[Dict[str, Any]] = None
    error_code: Optional[str] = None
    error_message: Optional[str] = None
    started_at_ms: Optional[int] = None
    completed_at_ms: Optional[int] = None


@dataclass
class WorkflowResult:
    """Aggregate execution result for a workflow."""

    workflow_id: str
    final_state: WorkflowState
    step_results: Dict[str, StepResult] = field(default_factory=dict)
    outputs: Dict[str, Any] = field(default_factory=dict)
    audit_events: list[Dict[str, Any]] = field(default_factory=list)
    progress_events: list[Dict[str, Any]] = field(default_factory=list)
    pending_approval_id: Optional[str] = None
    error_code: Optional[str] = None
    error_message: Optional[str] = None
    started_at_ms: Optional[int] = None
    completed_at_ms: Optional[int] = None
