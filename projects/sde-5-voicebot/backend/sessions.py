"""Session lifecycle management, event emission, and mock gateway orchestration."""

from __future__ import annotations

import base64
import binascii
from datetime import datetime, timedelta
import logging
import re
from typing import Any, Callable
import uuid

from pydantic import BaseModel, ConfigDict, Field

from backend.config import AppSettings
from backend.errors import BackendError, NormalizedErrorCode, map_domain_error
from backend.events import InMemoryEventRepository, SessionEventType
from backend.gateways import (
    ComponentStatus,
    GatewayRegistry,
    ReasoningGatewayOutput,
    WorkflowGatewayOutput,
)
from backend.repository import SessionRepositoryProtocol
from backend.session_models import (
    Clock,
    EXPIRABLE_STATES,
    SessionRecord,
    SessionState,
    TERMINAL_STATES,
    default_utc_clock,
    is_legal_transition,
    normalize_utc,
)


_LOGGER = logging.getLogger("voicebot.backend")
_VALID_IDEMPOTENCY_KEY_RE = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")


class ProcessAudioRequest(BaseModel):
    """Validated input for the end-to-end mock Audio->STT->Reasoning->Workflow flow."""

    model_config = ConfigDict(extra="forbid")

    chunk_id: str = Field(min_length=1, max_length=128)
    sequence_id: int = Field(ge=0)
    audio_base64: str = Field(min_length=1, max_length=65536)
    sample_rate: int = Field(default=16000, ge=8000, le=96000)
    channels: int = Field(default=1, ge=1, le=2)
    sample_width: int = Field(default=2, ge=1, le=4)
    timestamp: float = Field(default=0.0, ge=0.0)
    audio_level: float = Field(default=0.8, ge=0.0, le=1.0)
    duration_ms: int = Field(default=300, ge=1, le=60000)
    context_opt_in: bool = False
    auto_approve_mock: bool = False


class ProcessAudioResponse(BaseModel):
    """Summary of one end-to-end mock pipeline execution."""

    model_config = ConfigDict(extra="forbid")

    session_id: str
    request_id: str
    correlation_id: str
    audio_accepted: bool
    dropped_chunks: int
    vad_speech_detected: bool
    transcript_segment_count: int
    reasoning: ReasoningGatewayOutput
    workflow: WorkflowGatewayOutput
    emitted_event_sequences: list[int]


def validate_idempotency_key(raw_key: str | None) -> str | None:
    """Validate an optional Idempotency-Key header value."""
    if raw_key is None:
        return None
    candidate = raw_key.strip()
    if not _VALID_IDEMPOTENCY_KEY_RE.fullmatch(candidate):
        raise BackendError(
            NormalizedErrorCode.INVALID_INPUT,
            "Invalid Idempotency-Key header format.",
            retryable=False,
            status_code=400,
        )
    return candidate


class SessionManager:
    """Coordinates W5 session lifecycle, events, expiry, and module gateways."""

    def __init__(
        self,
        settings: AppSettings,
        repository: SessionRepositoryProtocol,
        gateways: GatewayRegistry,
        clock: Clock | None = None,
        on_stop_cleanup: Callable[[SessionRecord], None] | None = None,
        event_repository: InMemoryEventRepository | None = None,
    ) -> None:
        self.settings = settings
        self.repository = repository
        self.gateways = gateways
        self._clock: Clock = clock or default_utc_clock
        self._on_stop_cleanup = on_stop_cleanup
        self.event_repository = event_repository or InMemoryEventRepository(
            retention_max_per_session=settings.event_retention_max_per_session,
            retention_ttl_seconds=settings.event_retention_ttl_seconds,
            max_payload_bytes=settings.max_event_payload_bytes,
            clock=self._clock,
        )

    def _now(self) -> datetime:
        return normalize_utc(self._clock())

    def readiness_components(self) -> dict[str, ComponentStatus]:
        """Aggregate component statuses across gateways and repository."""
        components = self.gateways.component_statuses()
        components["session_repository"] = self.repository.status()
        return components

    def _emit_event(
        self,
        *,
        session_id: str,
        event_type: SessionEventType,
        correlation_id: str,
        payload: dict[str, Any],
    ) -> int:
        event = self.event_repository.publish(
            session_id=session_id,
            event_type=event_type,
            correlation_id=correlation_id,
            payload=payload,
        )
        return event.sequence_id

    def create_session(
        self,
        *,
        correlation_id: str,
        ttl_seconds: int | None = None,
        idempotency_key: str | None = None,
        owner_id: str = "local-dev",
    ) -> tuple[SessionRecord, bool]:
        """Create a new session in `created` state, or replay an idempotent creation."""
        validated_key = validate_idempotency_key(idempotency_key)
        resolved_ttl = (
            ttl_seconds if ttl_seconds is not None else self.settings.session_ttl_seconds
        )
        fingerprint = f"owner={owner_id};ttl={resolved_ttl}"

        if validated_key is not None:
            existing_entry = self.repository.get_idempotency_record("create", validated_key)
            if existing_entry is not None:
                existing_id, existing_fp = existing_entry
                if existing_fp != fingerprint:
                    raise BackendError(
                        NormalizedErrorCode.INVALID_INPUT,
                        "Idempotency-Key was already used with different session parameters.",
                        retryable=False,
                        status_code=409,
                    )
                existing_record = self.get_session(existing_id)
                return existing_record, True

        now = self._now()
        session_id = f"sess-{uuid.uuid4().hex}"
        record = SessionRecord(
            session_id=session_id,
            state=SessionState.CREATED,
            created_at=now,
            updated_at=now,
            expires_at=now + timedelta(seconds=resolved_ttl),
            correlation_id=correlation_id,
            version=1,
            mock_mode=self.settings.mock_mode,
            owner_id=owner_id,
        )
        stored = self.repository.create(record)
        if validated_key is not None:
            self.repository.save_idempotency_record(
                "create", validated_key, stored.session_id, fingerprint
            )

        self._emit_event(
            session_id=stored.session_id,
            event_type=SessionEventType.SESSION_CREATED,
            correlation_id=correlation_id,
            payload={
                "state": stored.state.value,
                "version": stored.version,
                "mock_mode": stored.mock_mode,
            },
        )
        _LOGGER.info(
            "Session created",
            extra={
                "extra_data": {
                    "session_id": stored.session_id,
                    "state": stored.state.value,
                    "version": stored.version,
                }
            },
        )
        return stored, False

    def _get_with_expiry_event_locked(
        self, session_id: str, now: datetime
    ) -> SessionRecord | None:
        before = self.repository.get(session_id, now=None)
        if before is None:
            return None
        after = self.repository.get(session_id, now=now)
        if (
            after is not None
            and before.state in EXPIRABLE_STATES
            and after.state == SessionState.EXPIRED
        ):
            self._emit_event(
                session_id=after.session_id,
                event_type=SessionEventType.SESSION_STATE_CHANGED,
                correlation_id=after.correlation_id,
                payload={
                    "from_state": before.state.value,
                    "to_state": SessionState.EXPIRED.value,
                    "version": after.version,
                    "action": "ttl_expired",
                },
            )
            self.event_repository.notify_stream_end(after.session_id)
        return after

    def get_session(self, session_id: str) -> SessionRecord:
        """Retrieve a session by ID, enforcing expiry before returning."""
        if not session_id or not session_id.strip():
            raise BackendError(
                NormalizedErrorCode.INVALID_INPUT,
                "Session identifier must not be empty.",
                retryable=False,
                status_code=400,
            )
        with self.repository.session_lock(session_id):
            record = self._get_with_expiry_event_locked(session_id, self._now())
            if record is None:
                raise BackendError(
                    NormalizedErrorCode.INVALID_INPUT,
                    "Session was not found.",
                    retryable=False,
                    status_code=404,
                    details_redacted={"session_id": session_id},
                )
            return record

    def _require_session_locked(self, session_id: str, now: datetime) -> SessionRecord:
        record = self._get_with_expiry_event_locked(session_id, now)
        if record is None:
            raise BackendError(
                NormalizedErrorCode.INVALID_INPUT,
                "Session was not found.",
                retryable=False,
                status_code=404,
                details_redacted={"session_id": session_id},
            )
        return record

    def _apply_transition(
        self,
        current: SessionRecord,
        target_state: SessionState,
        now: datetime,
        *,
        action: str,
        allowed_from: frozenset[SessionState] | None = None,
        failure_code: str | None = None,
        correlation_id: str | None = None,
    ) -> SessionRecord:
        allowed_by_table = is_legal_transition(current.state, target_state)
        allowed_by_action = allowed_from is None or current.state in allowed_from
        if not allowed_by_table or not allowed_by_action:
            if current.state == SessionState.EXPIRED:
                message = "Session has expired and cannot perform this operation."
                reason = "session_expired"
            elif current.state in TERMINAL_STATES:
                message = (
                    f"Session is in terminal state '{current.state.value}' "
                    f"and cannot transition to '{target_state.value}'."
                )
                reason = "terminal_state"
            else:
                message = (
                    f"Illegal session transition from '{current.state.value}' "
                    f"to '{target_state.value}' for action '{action}'."
                )
                reason = "illegal_transition"
            raise BackendError(
                NormalizedErrorCode.INVALID_INPUT,
                message,
                retryable=False,
                status_code=409,
                details_redacted={
                    "session_id": current.session_id,
                    "current_state": current.state.value,
                    "target_state": target_state.value,
                    "action": action,
                    "reason": reason,
                },
            )

        updated = current.model_copy(
            update={
                "state": target_state,
                "updated_at": now,
                "version": current.version + 1,
                "failure_code": (
                    failure_code
                    if target_state == SessionState.FAILED
                    else current.failure_code
                ),
            },
            deep=True,
        )
        persisted = self.repository.update_if_version(updated, current.version)
        self._emit_event(
            session_id=persisted.session_id,
            event_type=SessionEventType.SESSION_STATE_CHANGED,
            correlation_id=correlation_id or persisted.correlation_id,
            payload={
                "from_state": current.state.value,
                "to_state": persisted.state.value,
                "version": persisted.version,
                "action": action,
            },
        )
        if persisted.state in TERMINAL_STATES:
            self.event_repository.notify_stream_end(persisted.session_id)

        _LOGGER.info(
            "Session state transitioned",
            extra={
                "extra_data": {
                    "session_id": persisted.session_id,
                    "from_state": current.state.value,
                    "to_state": persisted.state.value,
                    "version": persisted.version,
                    "action": action,
                }
            },
        )
        return persisted

    def transition_state(
        self,
        session_id: str,
        target_state: SessionState,
        *,
        action: str = "transition",
        failure_code: str | None = None,
        correlation_id: str | None = None,
    ) -> SessionRecord:
        """Apply an explicit legal transition using the centralized transition table."""
        with self.repository.session_lock(session_id):
            now = self._now()
            current = self._require_session_locked(session_id, now)
            return self._apply_transition(
                current,
                target_state,
                now,
                action=action,
                failure_code=failure_code,
                correlation_id=correlation_id,
            )

    def start_session(
        self,
        session_id: str,
        idempotency_key: str | None = None,
        correlation_id: str | None = None,
    ) -> tuple[SessionRecord, bool]:
        """Transition `created -> active`, or replay idempotently if already `active`."""
        validate_idempotency_key(idempotency_key)
        with self.repository.session_lock(session_id):
            now = self._now()
            current = self._require_session_locked(session_id, now)
            if current.state == SessionState.ACTIVE:
                return current, True
            updated = self._apply_transition(
                current,
                SessionState.ACTIVE,
                now,
                action="start",
                allowed_from=frozenset({SessionState.CREATED}),
                correlation_id=correlation_id,
            )
            return updated, False

    def pause_session(
        self,
        session_id: str,
        idempotency_key: str | None = None,
        correlation_id: str | None = None,
    ) -> tuple[SessionRecord, bool]:
        """Transition `active -> paused`, or replay idempotently if already `paused`."""
        validate_idempotency_key(idempotency_key)
        with self.repository.session_lock(session_id):
            now = self._now()
            current = self._require_session_locked(session_id, now)
            if current.state == SessionState.PAUSED:
                return current, True
            updated = self._apply_transition(
                current,
                SessionState.PAUSED,
                now,
                action="pause",
                correlation_id=correlation_id,
            )
            return updated, False

    def resume_session(
        self,
        session_id: str,
        idempotency_key: str | None = None,
        correlation_id: str | None = None,
    ) -> tuple[SessionRecord, bool]:
        """Transition `paused -> active`, or replay idempotently if already `active`."""
        validate_idempotency_key(idempotency_key)
        with self.repository.session_lock(session_id):
            now = self._now()
            current = self._require_session_locked(session_id, now)
            if current.state == SessionState.ACTIVE:
                return current, True
            updated = self._apply_transition(
                current,
                SessionState.ACTIVE,
                now,
                action="resume",
                allowed_from=frozenset({SessionState.PAUSED}),
                correlation_id=correlation_id,
            )
            return updated, False

    def begin_stop(
        self, session_id: str, correlation_id: str | None = None
    ) -> tuple[SessionRecord, bool]:
        """Transition `created|active|paused -> stopping` without completing."""
        with self.repository.session_lock(session_id):
            now = self._now()
            current = self._require_session_locked(session_id, now)
            if current.state in {SessionState.STOPPING, SessionState.COMPLETED}:
                return current, True
            updated = self._apply_transition(
                current,
                SessionState.STOPPING,
                now,
                action="begin_stop",
                correlation_id=correlation_id,
            )
            return updated, False

    def complete_stop(
        self, session_id: str, correlation_id: str | None = None
    ) -> tuple[SessionRecord, bool]:
        """Transition `stopping -> completed` (direct completion is rejected)."""
        with self.repository.session_lock(session_id):
            now = self._now()
            current = self._require_session_locked(session_id, now)
            if current.state == SessionState.COMPLETED:
                return current, True
            updated = self._apply_transition(
                current,
                SessionState.COMPLETED,
                now,
                action="complete_stop",
                correlation_id=correlation_id,
            )
            return updated, False

    def stop_session(
        self,
        session_id: str,
        idempotency_key: str | None = None,
        correlation_id: str | None = None,
    ) -> tuple[SessionRecord, bool]:
        """Stop a session via `-> stopping -> completed`, idempotently if completed."""
        validate_idempotency_key(idempotency_key)
        with self.repository.session_lock(session_id):
            now = self._now()
            current = self._require_session_locked(session_id, now)
            if current.state == SessionState.COMPLETED:
                return current, True

            if current.state != SessionState.STOPPING:
                stopping = self._apply_transition(
                    current,
                    SessionState.STOPPING,
                    now,
                    action="stop",
                    correlation_id=correlation_id,
                )
            else:
                stopping = current

            if self._on_stop_cleanup is not None:
                try:
                    self._on_stop_cleanup(stopping.model_copy(deep=True))
                except Exception as exc:
                    _LOGGER.error(
                        "Session stop cleanup failed",
                        extra={
                            "extra_data": {
                                "session_id": stopping.session_id,
                                "exception_type": type(exc).__name__,
                            }
                        },
                    )
                    self._apply_transition(
                        stopping,
                        SessionState.FAILED,
                        self._now(),
                        action="stop_cleanup_failed",
                        failure_code="INTERNAL_ERROR",
                        correlation_id=correlation_id,
                    )
                    raise BackendError(
                        NormalizedErrorCode.INTERNAL_ERROR,
                        "Session stop cleanup failed.",
                        retryable=False,
                        status_code=500,
                        details_redacted={"session_id": stopping.session_id},
                    ) from None

            completed = self._apply_transition(
                stopping,
                SessionState.COMPLETED,
                self._now(),
                action="complete_stop",
                correlation_id=correlation_id,
            )
            return completed, False

    def fail_session(
        self,
        session_id: str,
        failure_code: str = "INTERNAL_ERROR",
        correlation_id: str | None = None,
    ) -> SessionRecord:
        """Transition a non-terminal session to `failed`."""
        with self.repository.session_lock(session_id):
            now = self._now()
            current = self._require_session_locked(session_id, now)
            if current.state == SessionState.FAILED:
                return current
            return self._apply_transition(
                current,
                SessionState.FAILED,
                now,
                action="fail",
                failure_code=failure_code,
                correlation_id=correlation_id,
            )

    def expire_session(self, session_id: str) -> SessionRecord:
        """Explicitly expire a session in `created|active|paused`."""
        with self.repository.session_lock(session_id):
            now = self._now()
            current = self._require_session_locked(session_id, now)
            if current.state == SessionState.EXPIRED:
                return current
            return self._apply_transition(
                current, SessionState.EXPIRED, now, action="expire"
            )

    def process_mock_audio(
        self,
        *,
        session_id: str,
        request_id: str,
        correlation_id: str,
        payload: ProcessAudioRequest,
    ) -> ProcessAudioResponse:
        """Execute end-to-end Audio -> STT -> Reasoning -> Workflow mock flow."""
        with self.repository.session_lock(session_id):
            session = self._require_session_locked(session_id, self._now())
            if session.state != SessionState.ACTIVE:
                raise BackendError(
                    NormalizedErrorCode.INVALID_INPUT,
                    f"Session must be 'active' to process audio (current='{session.state.value}').",
                    retryable=False,
                    status_code=409,
                    details_redacted={
                        "session_id": session_id,
                        "current_state": session.state.value,
                    },
                )

        try:
            audio_bytes = base64.b64decode(payload.audio_base64, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise BackendError(
                NormalizedErrorCode.INVALID_INPUT,
                "audio_base64 is not valid base64-encoded audio.",
                retryable=False,
                status_code=400,
            ) from exc

        emitted_sequences: list[int] = []
        try:
            audio_result = self.gateways.audio.ingest_chunk(
                session_id=session_id,
                request_id=request_id,
                correlation_id=correlation_id,
                audio_bytes=audio_bytes,
                sample_rate=payload.sample_rate,
                channels=payload.channels,
                sample_width=payload.sample_width,
                sequence_id=payload.sequence_id,
                timestamp=payload.timestamp,
                audio_level=payload.audio_level,
                duration_ms=payload.duration_ms,
            )
            emitted_sequences.append(
                self._emit_event(
                    session_id=session_id,
                    event_type=SessionEventType.AUDIO_CHUNK_ACCEPTED,
                    correlation_id=correlation_id,
                    payload={
                        "chunk_id": payload.chunk_id,
                        "sequence_id": payload.sequence_id,
                        "accepted": audio_result.accepted,
                        "dropped_chunks": audio_result.dropped_chunks,
                    },
                )
            )
            emitted_sequences.append(
                self._emit_event(
                    session_id=session_id,
                    event_type=SessionEventType.AUDIO_VAD_STATE,
                    correlation_id=correlation_id,
                    payload={"vad_speech_detected": audio_result.vad_speech_detected},
                )
            )

            start_ms = round(audio_result.chunk.timestamp * 1000)
            end_ms = start_ms + payload.duration_ms
            stt_events = self.gateways.transcription.transcribe_audio_chunk(
                session_id=session_id,
                request_id=request_id,
                correlation_id=correlation_id,
                chunk_id=payload.chunk_id,
                chunk=audio_result.chunk,
                start_ms=start_ms,
                end_ms=end_ms,
            )
            segments_text: list[str] = []
            for stt_event in stt_events:
                if stt_event.segment is not None:
                    segments_text.append(stt_event.segment.text)
                    emitted_sequences.append(
                        self._emit_event(
                            session_id=session_id,
                            event_type=SessionEventType.TRANSCRIPT_EVENT,
                            correlation_id=correlation_id,
                            payload={
                                "event_id": stt_event.event_id,
                                "segment_id": stt_event.segment.segment_id,
                                "chunk_id": stt_event.segment.chunk_id,
                                "sequence_number": stt_event.segment.sequence_number,
                                "is_final": stt_event.segment.is_final,
                                "confidence": stt_event.segment.confidence,
                                "language": stt_event.segment.language,
                            },
                        )
                    )

            combined_transcript = " ".join(segments_text).strip()
            reasoning_out = self.gateways.reasoning.reason(
                session_id=session_id,
                request_id=request_id,
                correlation_id=correlation_id,
                transcript_text=combined_transcript,
                context_opt_in=payload.context_opt_in,
            )
            emitted_sequences.append(
                self._emit_event(
                    session_id=session_id,
                    event_type=SessionEventType.REASONING_COMPLETED,
                    correlation_id=correlation_id,
                    payload={
                        "suggested_action": reasoning_out.suggested_action,
                        "confidence": reasoning_out.confidence,
                        "integration_mode": reasoning_out.integration_mode,
                    },
                )
            )

            workflow_out = self.gateways.workflow.propose_action(
                session_id=session_id,
                request_id=request_id,
                correlation_id=correlation_id,
                suggested_action=reasoning_out.suggested_action,
                confidence=reasoning_out.confidence,
                auto_approve_mock=payload.auto_approve_mock,
            )
            wf_event_type = (
                SessionEventType.WORKFLOW_APPROVAL_REQUESTED
                if workflow_out.approval_status == "pending"
                else SessionEventType.WORKFLOW_COMPLETED
            )
            emitted_sequences.append(
                self._emit_event(
                    session_id=session_id,
                    event_type=wf_event_type,
                    correlation_id=correlation_id,
                    payload={
                        "proposal_id": workflow_out.proposal_id,
                        "action_name": workflow_out.action_name,
                        "approval_required": workflow_out.approval_required,
                        "approval_status": workflow_out.approval_status,
                        "executed": workflow_out.executed,
                        "integration_mode": workflow_out.integration_mode,
                    },
                )
            )

            return ProcessAudioResponse(
                session_id=session_id,
                request_id=request_id,
                correlation_id=correlation_id,
                audio_accepted=audio_result.accepted,
                dropped_chunks=audio_result.dropped_chunks,
                vad_speech_detected=audio_result.vad_speech_detected,
                transcript_segment_count=len(segments_text),
                reasoning=reasoning_out,
                workflow=workflow_out,
                emitted_event_sequences=emitted_sequences,
            )
        except Exception as exc:
            mapped = map_domain_error(exc)
            self._emit_event(
                session_id=session_id,
                event_type=SessionEventType.SESSION_ERROR,
                correlation_id=correlation_id,
                payload={
                    "code": mapped.code.value,
                    "retryable": mapped.retryable,
                    "message_safe_for_user": mapped.message_safe_for_user,
                },
            )
            raise mapped from exc
