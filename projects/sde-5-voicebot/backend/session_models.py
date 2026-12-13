"""Session domain models, exact lifecycle states, and centralized transitions."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Callable
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


Clock = Callable[[], datetime]


def default_utc_clock() -> datetime:
    """Return the current timezone-aware UTC timestamp."""
    return datetime.now(timezone.utc)


def normalize_utc(timestamp: datetime) -> datetime:
    """Validate a timezone-aware datetime and normalize it to UTC."""
    if timestamp.tzinfo is None or timestamp.utcoffset() is None:
        raise ValueError("Timestamps must be timezone-aware UTC datetimes.")
    return timestamp.astimezone(timezone.utc)


class SessionState(str, Enum):
    """Exact W5 session lifecycle states."""

    CREATED = "created"
    ACTIVE = "active"
    PAUSED = "paused"
    STOPPING = "stopping"
    COMPLETED = "completed"
    FAILED = "failed"
    EXPIRED = "expired"


TERMINAL_STATES: frozenset[SessionState] = frozenset(
    {
        SessionState.COMPLETED,
        SessionState.FAILED,
        SessionState.EXPIRED,
    }
)

LEGAL_TRANSITIONS: dict[SessionState, frozenset[SessionState]] = {
    SessionState.CREATED: frozenset(
        {
            SessionState.ACTIVE,
            SessionState.STOPPING,
            SessionState.FAILED,
            SessionState.EXPIRED,
        }
    ),
    SessionState.ACTIVE: frozenset(
        {
            SessionState.PAUSED,
            SessionState.STOPPING,
            SessionState.FAILED,
            SessionState.EXPIRED,
        }
    ),
    SessionState.PAUSED: frozenset(
        {
            SessionState.ACTIVE,
            SessionState.STOPPING,
            SessionState.FAILED,
            SessionState.EXPIRED,
        }
    ),
    SessionState.STOPPING: frozenset(
        {
            SessionState.COMPLETED,
            SessionState.FAILED,
        }
    ),
    SessionState.COMPLETED: frozenset(),
    SessionState.FAILED: frozenset(),
    SessionState.EXPIRED: frozenset(),
}

EXPIRABLE_STATES: frozenset[SessionState] = frozenset(
    {
        SessionState.CREATED,
        SessionState.ACTIVE,
        SessionState.PAUSED,
    }
)


def is_legal_transition(current: SessionState, target: SessionState) -> bool:
    """Return True if transitioning from current to target is permitted."""
    return target in LEGAL_TRANSITIONS[current]


class SessionRecord(BaseModel):
    """Internal persisted session entity with optimistic concurrency version."""

    model_config = ConfigDict(extra="forbid", validate_assignment=True)

    session_id: str = Field(min_length=1, max_length=128)
    state: SessionState
    created_at: datetime
    updated_at: datetime
    expires_at: datetime
    correlation_id: str = Field(min_length=1, max_length=128)
    version: int = Field(default=1, ge=1)
    mock_mode: bool = True
    owner_id: str = Field(default="local-dev", min_length=1, max_length=64)
    failure_code: str | None = None

    @field_validator("created_at", "updated_at", "expires_at")
    @classmethod
    def ensure_utc_timestamp(cls, value: datetime) -> datetime:
        return normalize_utc(value)

    @model_validator(mode="after")
    def validate_timestamps(self) -> SessionRecord:
        if self.expires_at <= self.created_at:
            raise ValueError("expires_at must be after created_at.")
        return self


class CreateSessionRequest(BaseModel):
    """Optional request payload for POST /sessions."""

    model_config = ConfigDict(extra="forbid")

    ttl_seconds: int | None = Field(default=None, ge=10, le=86400)


class SessionResponse(BaseModel):
    """API representation of a session and current request tracking metadata."""

    model_config = ConfigDict(extra="forbid")

    session_id: str
    state: SessionState
    created_at: datetime
    updated_at: datetime
    expires_at: datetime
    correlation_id: str
    version: int
    mock_mode: bool
    request_id: str
    idempotent_replay: bool = False

    @classmethod
    def from_record(
        cls,
        record: SessionRecord,
        *,
        request_id: str,
        idempotent_replay: bool = False,
    ) -> SessionResponse:
        return cls(
            session_id=record.session_id,
            state=record.state,
            created_at=record.created_at,
            updated_at=record.updated_at,
            expires_at=record.expires_at,
            correlation_id=record.correlation_id,
            version=record.version,
            mock_mode=record.mock_mode,
            request_id=request_id,
            idempotent_replay=idempotent_replay,
        )
