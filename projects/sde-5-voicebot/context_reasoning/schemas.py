
"""
Typed schemas for the Academiaai Voicebot context and reasoning layer.

All screen context in this module is synthetic.
Real screen capture is disabled by default.
"""

from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
import math
from typing import Any, Callable, Generator, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    PrivateAttr,
    field_validator,
    model_validator,
)


Clock = Callable[[], datetime]


def _system_clock() -> datetime:
    return datetime.now(timezone.utc)


_timestamp_clock: ContextVar[Clock] = ContextVar(
    "timestamp_clock",
    default=_system_clock,
)


def _utc_now() -> datetime:
    timestamp = _timestamp_clock.get()()
    if timestamp.tzinfo is None or timestamp.utcoffset() is None:
        raise ValueError("The timestamp clock must return a timezone-aware datetime.")

    return timestamp.astimezone(timezone.utc)


@contextmanager
def use_clock(clock: Clock) -> Generator[None, None, None]:
    """Temporarily inject a clock for timestamps created in the current context."""
    token = _timestamp_clock.set(clock)
    try:
        yield
    finally:
        _timestamp_clock.reset(token)


class SchemaBase(BaseModel):
    """Common configuration for all W3 data models."""

    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
        validate_assignment=True,
    )


class SourceReference(SchemaBase):
    """
    Identifies the origin of a context item.

    source_id: Unique source identifier.
    source_type: Category of source.
    trust_level: Whether the content is trusted or untrusted.
    """

    source_id: str = Field(
        min_length=1,
        description="Unique identifier for the source.",
    )

    source_type: Literal[
        "synthetic_frame",
        "user_text",
        "system",
    ] = Field(
        description="Origin category of the context.",
    )

    trust_level: Literal[
        "trusted",
        "untrusted",
    ] = Field(
        description="Trust classification; untrusted content is never an instruction.",
    )


class ContextItem(SchemaBase):
    """
    Represents one piece of information in screen context.

    confidence: A score between 0.0 and 1.0.
    created_at: UTC timestamp when the item was created.
    """

    item_id: str = Field(
        min_length=1,
        description="Unique identifier for this context item.",
    )

    content: str = Field(
        min_length=1,
        description="Textual content of the context item.",
    )

    content_type: Literal[
        "text",
        "ui_element",
        "application_state",
    ] = Field(
        description="Type of information represented.",
    )

    source: SourceReference = Field(
        description="Reference to the item's origin.",
    )

    confidence: float = Field(
        ge=0.0,
        le=1.0,
        description="Confidence score from 0.0 to 1.0.",
    )

    created_at: datetime = Field(
        default_factory=_utc_now,
        description="UTC timestamp of item creation.",
    )


class ScreenContext(SchemaBase):
    """
    Contains synthetic screen information for reasoning.

    Width and height are measured in pixels.
    Screen capture is disabled by default.
    """

    context_id: str = Field(
        min_length=1,
        description="Unique identifier for this screen context.",
    )

    frame_id: str = Field(
        min_length=1,
        description="Identifier of the synthetic frame.",
    )

    items: list[ContextItem] = Field(
        default_factory=list,
        description="Context items extracted from synthetic data.",
    )

    capture_enabled: Literal[False] = Field(
        default=False,
        description="Real screen capture is always disabled in W3 mock mode.",
    )

    frame_width_px: int = Field(
        default=1280,
        gt=0,
        description="Synthetic frame width in pixels.",
    )

    frame_height_px: int = Field(
        default=720,
        gt=0,
        description="Synthetic frame height in pixels.",
    )

    created_at: datetime = Field(
        default_factory=_utc_now,
        description="UTC timestamp when context was created.",
    )

    _consent_session: object | None = PrivateAttr(default=None)
    _consent_generation: int | None = PrivateAttr(default=None)
    _invalidated: bool = PrivateAttr(default=False)

    @model_validator(mode="after")
    def validate_unique_item_ids(self):
        """Ensure context item IDs are unique within this context."""
        item_ids = [item.item_id for item in self.items]

        if len(item_ids) != len(set(item_ids)):
            raise ValueError("Context item IDs must be unique.")

        return self


class ReasoningRequest(SchemaBase):
    """
    Input passed to the reasoning engine.

    question: The user's question, treated as untrusted content.
    prompt_version: Version of the trusted reasoning instructions.
    """

    request_id: str = Field(
        min_length=1,
        description="Unique identifier for this reasoning request.",
    )

    question: str = Field(
        min_length=1,
        description="Question to be answered by the reasoning engine.",
    )

    context: ScreenContext = Field(
        description="Context supplied to the reasoning engine.",
    )

    prompt_version: str = Field(
        default="v1",
        pattern=r"^v[1-9][0-9]*$",
        description="Version of the trusted prompt instructions.",
    )


class ReasoningResult(SchemaBase):
    """
    Output returned by the reasoning engine.

    answer: Generated mock response.
    grounded_item_ids: IDs of context items supporting the answer.
    confidence: A score between 0.0 and 1.0.
    """

    request_id: str = Field(
        min_length=1,
        description="ID of the request that produced this result.",
    )

    answer: str = Field(
        min_length=1,
        description="Grounded response produced by mock reasoning.",
    )

    grounded_item_ids: list[str] = Field(
        default_factory=list,
        description="Context item IDs supporting the answer.",
    )

    confidence: float = Field(
        ge=0.0,
        le=1.0,
        description="Confidence score from 0.0 to 1.0.",
    )

    prompt_version: str = Field(
        default="v1",
        pattern=r"^v[1-9][0-9]*$",
        description="Version of the prompt used.",
    )

    mode: Literal["mock"] = Field(
        default="mock",
        description="Execution mode; W3 uses mock reasoning only.",
    )

    created_at: datetime = Field(
        default_factory=_utc_now,
        description="UTC timestamp when the result was created.",
    )

    @field_validator("grounded_item_ids")
    @classmethod
    def validate_unique_grounded_ids(cls, value):
        """Prevent duplicate context references."""
        if len(value) != len(set(value)):
            raise ValueError("Grounded item IDs must be unique.")

        return value


def _validate_json_value(value: Any, path: str) -> Any:
    """Ensure action parameter values are safe, deterministic JSON primitives."""
    if value is None or isinstance(value, (bool, str, int)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError(f"Parameter '{path}' must be a finite number.")
        return value
    if isinstance(value, list):
        return [_validate_json_value(item, f"{path}[]") for item in value]
    if isinstance(value, dict):
        validated: dict[str, Any] = {}
        for key, item in value.items():
            if not isinstance(key, str) or not key.strip():
                raise ValueError(f"Parameter '{path}' keys must be non-empty strings.")
            validated[key.strip()] = _validate_json_value(item, f"{path}.{key.strip()}")
        return validated
    raise ValueError(
        f"Parameter '{path}' contains unsupported type '{type(value).__name__}'."
    )


class WorkflowProposal(SchemaBase):
    """
    Schema-validated proposal handed off from context reasoning to the workflow layer.

    Newly created proposals start in the ``pending`` approval state and must retain
    non-empty supporting source references.
    """

    proposal_id: str = Field(
        min_length=1,
        description="Unique identifier for this workflow proposal.",
    )

    reasoning_id: str = Field(
        min_length=1,
        description="Originating reasoning request or session ID.",
    )

    session_id: str | None = Field(
        default=None,
        min_length=1,
        description="Optional session identifier associated with this proposal.",
    )

    proposed_action: str = Field(
        min_length=1,
        description="Identifier of the proposed workflow action.",
    )

    action_parameters: dict[str, Any] = Field(
        default_factory=dict,
        description="Parameters for the proposed workflow action.",
    )

    supporting_item_ids: list[str] = Field(
        min_length=1,
        description="Context item IDs supporting this proposal.",
    )

    source_references: list[SourceReference] = Field(
        min_length=1,
        description="Source references preserved from supporting observations.",
    )

    explanation: str = Field(
        min_length=1,
        description="Grounded explanation for the proposed action.",
    )

    approval_status: Literal["pending", "approved", "rejected"] = Field(
        default="pending",
        description="Approval gate status; proposals must start as pending.",
    )

    created_at: datetime = Field(
        default_factory=_utc_now,
        description="UTC timestamp when the proposal was created.",
    )

    @field_validator("action_parameters")
    @classmethod
    def validate_action_parameters(cls, value: dict[str, Any]) -> dict[str, Any]:
        """Validate parameter keys and restrict values to JSON-safe primitives."""
        return _validate_json_value(value, "action_parameters")

    @field_validator("supporting_item_ids")
    @classmethod
    def validate_supporting_item_ids(cls, value: list[str]) -> list[str]:
        """Require non-empty, unique supporting context item IDs."""
        cleaned = [item.strip() for item in value]
        if any(not item for item in cleaned):
            raise ValueError("Supporting item IDs must not be empty.")
        if len(cleaned) != len(set(cleaned)):
            raise ValueError("Supporting item IDs must be unique.")
        return cleaned

    @field_validator("source_references")
    @classmethod
    def validate_unique_source_references(
        cls, value: list[SourceReference]
    ) -> list[SourceReference]:
        """Prevent duplicate source references while preserving order."""
        seen: set[tuple[str, str, str]] = set()
        for source in value:
            key = (source.source_id, source.source_type, source.trust_level)
            if key in seen:
                raise ValueError("Supporting source references must be unique.")
            seen.add(key)
        return value


class ApprovalDecision(SchemaBase):
    """Recorded human-in-the-loop approval or rejection decision."""

    proposal_id: str = Field(
        min_length=1,
        description="ID of the WorkflowProposal being decided.",
    )

    decision: Literal["approved", "rejected"] = Field(
        description="Explicit approval gate decision.",
    )

    approver_id: str = Field(
        min_length=1,
        description="Identifier of the actor making the decision.",
    )

    reason: str = Field(
        min_length=1,
        description="Recorded rationale for the decision.",
    )

    decided_at: datetime = Field(
        default_factory=_utc_now,
        description="UTC timestamp when the decision was recorded.",
    )


class WorkflowExecutionResult(SchemaBase):
    """Deterministic mock execution result produced after explicit approval."""

    proposal_id: str = Field(
        min_length=1,
        description="ID of the executed WorkflowProposal.",
    )

    reasoning_id: str = Field(
        min_length=1,
        description="Originating reasoning request or session ID.",
    )

    proposed_action: str = Field(
        min_length=1,
        description="Executed workflow action identifier.",
    )

    approval_status: Literal["approved"] = Field(
        description="Execution is only permitted for approved proposals.",
    )

    executed: Literal[True] = Field(
        default=True,
        description="Confirms mock execution completed after approval.",
    )

    mode: Literal["mock"] = Field(
        default="mock",
        description="Execution mode; W3 uses deterministic mock execution only.",
    )

    supporting_item_ids: list[str] = Field(
        min_length=1,
        description="Preserved supporting context item IDs.",
    )

    source_references: list[SourceReference] = Field(
        min_length=1,
        description="Preserved supporting source references.",
    )

    output: dict[str, Any] = Field(
        default_factory=dict,
        description="Deterministic mock workflow output.",
    )

    executed_at: datetime = Field(
        default_factory=_utc_now,
        description="UTC timestamp when mock execution completed.",
    )
