"""Session lifecycle management with explicit transitions, idempotency, and expiry."""

from __future__ import annotations

from datetime import datetime, timedelta
import logging
import re
from typing import Callable
import uuid

from backend.config import AppSettings
from backend.errors import BackendError, NormalizedErrorCode
from backend.gateways import ComponentStatus, GatewayRegistry
from backend.repository import SessionRepositoryProtocol
from backend.session_models import (
    Clock,
    SessionRecord,
    SessionState,
    TERMINAL_STATES,
    default_utc_clock,
    is_legal_transition,
    normalize_utc,
)


_LOGGER = logging.getLogger("voicebot.backend")
_VALID_IDEMPOTENCY_KEY_RE = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")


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
    """Coordinates W5 session lifecycle, expiry, concurrency, and readiness."""

    def __init__(
        self,
        settings: AppSettings,
        repository: SessionRepositoryProtocol,
        gateways: GatewayRegistry,
        clock: Clock | None = None,
        on_stop_cleanup: Callable[[SessionRecord], None] | None = None,
    ) -> None:
        self.settings = settings
        self.repository = repository
        self.gateways = gateways
        self._clock: Clock = clock or default_utc_clock
        self._on_stop_cleanup = on_stop_cleanup

    def _now(self) -> datetime:
        return normalize_utc(self._clock())

    def readiness_components(self) -> dict[str, ComponentStatus]:
        """Aggregate component statuses across gateways and repository."""
        components = self.gateways.component_statuses()
        components["session_repository"] = self.repository.status()
        return components

    def create_session(
        self,
        *,
        correlation_id: str,
        ttl_seconds: int | None = None,
        idempotency_key: str | None = None,
    ) -> tuple[SessionRecord, bool]:
        """Create a new session in `created` state, or replay an idempotent creation."""
        validated_key = validate_idempotency_key(idempotency_key)
        resolved_ttl = (
            ttl_seconds if ttl_seconds is not None else self.settings.session_ttl_seconds
        )
        fingerprint = f"ttl={resolved_ttl}"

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
        )
        stored = self.repository.create(record)
        if validated_key is not None:
            self.repository.save_idempotency_record(
                "create", validated_key, stored.session_id, fingerprint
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
            record = self.repository.get(session_id, now=self._now())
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
        record = self.repository.get(session_id, now=now)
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
                    failure_code if target_state == SessionState.FAILED else current.failure_code
                ),
            },
            deep=True,
        )
        persisted = self.repository.update_if_version(updated, current.version)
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
            )

    def start_session(
        self, session_id: str, idempotency_key: str | None = None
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
            )
            return updated, False

    def pause_session(
        self, session_id: str, idempotency_key: str | None = None
    ) -> tuple[SessionRecord, bool]:
        """Transition `active -> paused`, or replay idempotently if already `paused`."""
        validate_idempotency_key(idempotency_key)
        with self.repository.session_lock(session_id):
            now = self._now()
            current = self._require_session_locked(session_id, now)
            if current.state == SessionState.PAUSED:
                return current, True
            updated = self._apply_transition(
                current, SessionState.PAUSED, now, action="pause"
            )
            return updated, False

    def resume_session(
        self, session_id: str, idempotency_key: str | None = None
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
            )
            return updated, False

    def begin_stop(self, session_id: str) -> tuple[SessionRecord, bool]:
        """Transition `created|active|paused -> stopping` without completing."""
        with self.repository.session_lock(session_id):
            now = self._now()
            current = self._require_session_locked(session_id, now)
            if current.state in {SessionState.STOPPING, SessionState.COMPLETED}:
                return current, True
            updated = self._apply_transition(
                current, SessionState.STOPPING, now, action="begin_stop"
            )
            return updated, False

    def complete_stop(self, session_id: str) -> tuple[SessionRecord, bool]:
        """Transition `stopping -> completed` (direct completion is rejected)."""
        with self.repository.session_lock(session_id):
            now = self._now()
            current = self._require_session_locked(session_id, now)
            if current.state == SessionState.COMPLETED:
                return current, True
            updated = self._apply_transition(
                current, SessionState.COMPLETED, now, action="complete_stop"
            )
            return updated, False

    def stop_session(
        self, session_id: str, idempotency_key: str | None = None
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
                    current, SessionState.STOPPING, now, action="stop"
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
                    )
                    raise BackendError(
                        NormalizedErrorCode.INTERNAL_ERROR,
                        "Session stop cleanup failed.",
                        retryable=False,
                        status_code=500,
                        details_redacted={"session_id": stopping.session_id},
                    ) from None

            completed = self._apply_transition(
                stopping, SessionState.COMPLETED, self._now(), action="complete_stop"
            )
            return completed, False

    def fail_session(
        self, session_id: str, failure_code: str = "INTERNAL_ERROR"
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
