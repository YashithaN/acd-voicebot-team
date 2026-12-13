"""Typed session event model, bounded in-memory event store, and SSE replay."""

from __future__ import annotations

import asyncio
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
import json
from threading import RLock
from typing import Any, Callable
import uuid

from pydantic import BaseModel, ConfigDict, Field, field_validator

from backend.errors import BackendError, NormalizedErrorCode
from backend.gateways import ComponentStatus
from backend.session_models import Clock, default_utc_clock, normalize_utc


class SessionEventType(str, Enum):
    """Typed W5 event categories emitted per session."""

    SESSION_CREATED = "session.created"
    SESSION_STATE_CHANGED = "session.state_changed"
    AUDIO_CHUNK_ACCEPTED = "audio.chunk_accepted"
    AUDIO_VAD_STATE = "audio.vad_state"
    TRANSCRIPT_EVENT = "transcript.event"
    REASONING_COMPLETED = "reasoning.completed"
    WORKFLOW_PROPOSED = "workflow.proposed"
    WORKFLOW_APPROVAL_REQUESTED = "workflow.approval_requested"
    WORKFLOW_COMPLETED = "workflow.completed"
    SESSION_ERROR = "session.error"


class SessionEvent(BaseModel):
    """Ordered, correlation-tracked event belonging to a single session."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    event_id: str = Field(min_length=1, max_length=128)
    session_id: str = Field(min_length=1, max_length=128)
    sequence_id: int = Field(ge=1)
    event_type: SessionEventType
    timestamp: datetime
    correlation_id: str = Field(min_length=1, max_length=128)
    payload: dict[str, Any] = Field(default_factory=dict)

    @field_validator("timestamp")
    @classmethod
    def ensure_utc_timestamp(cls, value: datetime) -> datetime:
        return normalize_utc(value)

    def to_sse_frame(self) -> str:
        """Serialize as an SSE frame carrying sequence_id as the SSE id."""
        return (
            f"id: {self.sequence_id}\n"
            f"event: {self.event_type.value}\n"
            f"data: {self.model_dump_json()}\n\n"
        )


class EventHistoryExpiredError(BackendError):
    """Raised when requested replay events have been evicted by retention limits."""

    def __init__(
        self,
        session_id: str,
        requested_after_sequence: int,
        earliest_available_sequence: int,
        latest_sequence_id: int,
    ) -> None:
        super().__init__(
            NormalizedErrorCode.INVALID_INPUT,
            "Requested event history has expired or been evicted; start a fresh stream.",
            retryable=False,
            status_code=410,
            details_redacted={
                "reason": "event_history_expired",
                "session_id": session_id,
                "requested_after_sequence": requested_after_sequence,
                "earliest_available_sequence": earliest_available_sequence,
                "latest_sequence_id": latest_sequence_id,
            },
        )


@dataclass
class _EventSubscriber:
    loop: asyncio.AbstractEventLoop
    queue: asyncio.Queue[SessionEvent | None]


@dataclass
class _SessionEventStream:
    lock: RLock = field(default_factory=RLock)
    events: deque[SessionEvent] = field(default_factory=deque)
    next_sequence_id: int = 1
    earliest_available_sequence: int = 1
    subscribers: list[_EventSubscriber] = field(default_factory=list)


def parse_sequence_cursor(
    last_event_id: str | None, after_sequence: int | None
) -> int:
    """Resolve and validate replay cursor from Last-Event-ID or query parameter."""
    if after_sequence is not None:
        if after_sequence < 0:
            raise BackendError(
                NormalizedErrorCode.INVALID_INPUT,
                "after_sequence must be a non-negative integer.",
                retryable=False,
                status_code=400,
            )
        return after_sequence

    if last_event_id is None:
        return 0

    candidate = last_event_id.strip()
    if not candidate:
        return 0
    try:
        parsed = int(candidate)
    except ValueError as exc:
        raise BackendError(
            NormalizedErrorCode.INVALID_INPUT,
            "Last-Event-ID must be a non-negative integer sequence cursor.",
            retryable=False,
            status_code=400,
        ) from exc
    if parsed < 0:
        raise BackendError(
            NormalizedErrorCode.INVALID_INPUT,
            "Last-Event-ID must be a non-negative integer sequence cursor.",
            retryable=False,
            status_code=400,
        )
    return parsed


class InMemoryEventRepository:
    """Thread-safe per-session event log with monotonic sequence IDs and retention."""

    def __init__(
        self,
        *,
        retention_max_per_session: int = 500,
        retention_ttl_seconds: int = 1800,
        max_payload_bytes: int = 16384,
        clock: Clock | None = None,
    ) -> None:
        self._repo_lock = RLock()
        self._streams: dict[str, _SessionEventStream] = {}
        self._retention_max = retention_max_per_session
        self._retention_ttl_seconds = retention_ttl_seconds
        self._max_payload_bytes = max_payload_bytes
        self._clock: Clock = clock or default_utc_clock

    def _now(self) -> datetime:
        return normalize_utc(self._clock())

    def _get_or_create_stream(self, session_id: str) -> _SessionEventStream:
        with self._repo_lock:
            stream = self._streams.get(session_id)
            if stream is None:
                stream = _SessionEventStream()
                self._streams[session_id] = stream
            return stream

    def _validate_payload(self, payload: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise BackendError(
                NormalizedErrorCode.INVALID_INPUT,
                "Event payload must be a JSON object.",
                retryable=False,
                status_code=400,
            )
        try:
            encoded = json.dumps(payload, separators=(",", ":"), allow_nan=False).encode(
                "utf-8"
            )
        except (TypeError, ValueError) as exc:
            raise BackendError(
                NormalizedErrorCode.INVALID_INPUT,
                "Event payload contains unsupported non-JSON values.",
                retryable=False,
                status_code=400,
            ) from exc
        if len(encoded) > self._max_payload_bytes:
            raise BackendError(
                NormalizedErrorCode.INVALID_INPUT,
                "Event payload exceeds the configured size limit.",
                retryable=False,
                status_code=413,
                details_redacted={"max_event_payload_bytes": self._max_payload_bytes},
            )
        return json.loads(encoded.decode("utf-8"))

    def _prune_locked(self, stream: _SessionEventStream, now: datetime) -> None:
        while stream.events:
            oldest = stream.events[0]
            age_seconds = (now - oldest.timestamp).total_seconds()
            if age_seconds >= self._retention_ttl_seconds:
                evicted = stream.events.popleft()
                stream.earliest_available_sequence = max(
                    stream.earliest_available_sequence, evicted.sequence_id + 1
                )
            else:
                break

        while len(stream.events) > self._retention_max:
            evicted = stream.events.popleft()
            stream.earliest_available_sequence = max(
                stream.earliest_available_sequence, evicted.sequence_id + 1
            )

    def publish(
        self,
        *,
        session_id: str,
        event_type: SessionEventType,
        correlation_id: str,
        payload: dict[str, Any] | None = None,
    ) -> SessionEvent:
        """Append an event with a monotonic per-session sequence_id and notify subscribers."""
        validated_payload = self._validate_payload(payload if payload is not None else {})
        stream = self._get_or_create_stream(session_id)
        now = self._now()

        with stream.lock:
            self._prune_locked(stream, now)
            seq = stream.next_sequence_id
            stream.next_sequence_id += 1
            event = SessionEvent(
                event_id=f"evt-{uuid.uuid4().hex}",
                session_id=session_id,
                sequence_id=seq,
                event_type=event_type,
                timestamp=now,
                correlation_id=correlation_id,
                payload=validated_payload,
            )
            stream.events.append(event)
            self._prune_locked(stream, now)
            subscribers = list(stream.subscribers)

        event_copy = event.model_copy(deep=True)
        for sub in subscribers:
            if not sub.loop.is_closed():
                try:
                    sub.loop.call_soon_threadsafe(sub.queue.put_nowait, event_copy)
                except RuntimeError:
                    pass
        return event_copy

    def _replay_locked(
        self, stream: _SessionEventStream, session_id: str, after_sequence: int
    ) -> list[SessionEvent]:
        self._prune_locked(stream, self._now())
        latest_seq = stream.next_sequence_id - 1
        if after_sequence < stream.earliest_available_sequence - 1:
            raise EventHistoryExpiredError(
                session_id=session_id,
                requested_after_sequence=after_sequence,
                earliest_available_sequence=stream.earliest_available_sequence,
                latest_sequence_id=latest_seq,
            )
        return [
            ev.model_copy(deep=True)
            for ev in stream.events
            if ev.sequence_id > after_sequence
        ]

    def replay(self, session_id: str, *, after_sequence: int = 0) -> list[SessionEvent]:
        """Return retained events with sequence_id > after_sequence, detecting expiry."""
        if after_sequence < 0:
            raise BackendError(
                NormalizedErrorCode.INVALID_INPUT,
                "after_sequence must be non-negative.",
                retryable=False,
                status_code=400,
            )
        stream = self._get_or_create_stream(session_id)
        with stream.lock:
            return self._replay_locked(stream, session_id, after_sequence)

    def subscribe_with_replay(
        self,
        session_id: str,
        *,
        after_sequence: int = 0,
        loop: asyncio.AbstractEventLoop,
    ) -> tuple[list[SessionEvent], asyncio.Queue[SessionEvent | None], int, Callable[[], None]]:
        """Atomically replay missed events and subscribe for subsequent live events."""
        stream = self._get_or_create_stream(session_id)
        queue: asyncio.Queue[SessionEvent | None] = asyncio.Queue()
        subscriber = _EventSubscriber(loop=loop, queue=queue)

        with stream.lock:
            replayed = self._replay_locked(stream, session_id, after_sequence)
            replayed_through = (
                replayed[-1].sequence_id if replayed else after_sequence
            )
            stream.subscribers.append(subscriber)

        def _unsubscribe() -> None:
            with stream.lock:
                if subscriber in stream.subscribers:
                    stream.subscribers.remove(subscriber)

        return replayed, queue, replayed_through, _unsubscribe

    def notify_stream_end(self, session_id: str) -> None:
        """Signal live SSE subscribers that the session has reached a terminal state."""
        stream = self._get_or_create_stream(session_id)
        with stream.lock:
            subscribers = list(stream.subscribers)
        for sub in subscribers:
            if not sub.loop.is_closed():
                try:
                    sub.loop.call_soon_threadsafe(sub.queue.put_nowait, None)
                except RuntimeError:
                    pass

    def status(self) -> ComponentStatus:
        """Report readiness for the in-memory event repository."""
        return ComponentStatus(
            status="ready_mock",
            mode="mock",
            detail="In-memory ordered session event repository initialized.",
        )
