"""In-memory repository for W5 session storage with optimistic concurrency."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime
from threading import RLock
from typing import Iterator, Protocol

from backend.errors import BackendError, NormalizedErrorCode
from backend.gateways import ComponentStatus
from backend.session_models import (
    EXPIRABLE_STATES,
    SessionRecord,
    SessionState,
    normalize_utc,
)


class SessionRepositoryProtocol(Protocol):
    """Storage abstraction suitable for in-memory or future persistent backends."""

    def count(self) -> int: ...

    def status(self) -> ComponentStatus: ...

    def session_lock(self, session_id: str) -> Iterator[None]: ...

    def create(self, record: SessionRecord) -> SessionRecord: ...

    def get(
        self, session_id: str, *, now: datetime | None = None
    ) -> SessionRecord | None: ...

    def update_if_version(
        self, record: SessionRecord, expected_version: int
    ) -> SessionRecord: ...

    def get_idempotency_record(
        self, scope: str, key: str
    ) -> tuple[str, str] | None: ...

    def save_idempotency_record(
        self, scope: str, key: str, session_id: str, fingerprint: str
    ) -> None: ...


class InMemorySessionRepository:
    """Thread-safe in-memory session repository with copy isolation and versioning."""

    def __init__(self) -> None:
        self._repo_lock = RLock()
        self._records: dict[str, SessionRecord] = {}
        self._session_locks: dict[str, RLock] = {}
        self._idempotency: dict[tuple[str, str], tuple[str, str]] = {}

    def count(self) -> int:
        """Return the number of stored session records."""
        with self._repo_lock:
            return len(self._records)

    def status(self) -> ComponentStatus:
        """Report readiness for the in-memory repository."""
        return ComponentStatus(
            status="ready_mock",
            mode="mock",
            detail="In-memory session repository initialized.",
        )

    @contextmanager
    def session_lock(self, session_id: str) -> Iterator[None]:
        """Serialize concurrent operations for the same session without blocking others."""
        with self._repo_lock:
            lock = self._session_locks.get(session_id)
            if lock is None:
                lock = RLock()
                self._session_locks[session_id] = lock
        with lock:
            yield

    def create(self, record: SessionRecord) -> SessionRecord:
        """Persist a new session record, returning an isolated deep copy."""
        stored = record.model_copy(deep=True)
        with self._repo_lock:
            if stored.session_id in self._records:
                raise BackendError(
                    NormalizedErrorCode.INVALID_INPUT,
                    "A session with this identifier already exists.",
                    retryable=False,
                    status_code=409,
                    details_redacted={"session_id": stored.session_id},
                )
            self._records[stored.session_id] = stored
            self._session_locks.setdefault(stored.session_id, RLock())
            return stored.model_copy(deep=True)

    def get(
        self, session_id: str, *, now: datetime | None = None
    ) -> SessionRecord | None:
        """Retrieve a session copy, atomically expiring it if past expires_at."""
        normalized_now = normalize_utc(now) if now is not None else None
        with self._repo_lock:
            current = self._records.get(session_id)
            if current is None:
                return None

            if (
                normalized_now is not None
                and current.state in EXPIRABLE_STATES
                and normalized_now >= current.expires_at
            ):
                expired = current.model_copy(
                    update={
                        "state": SessionState.EXPIRED,
                        "updated_at": normalized_now,
                        "version": current.version + 1,
                    },
                    deep=True,
                )
                self._records[session_id] = expired
                return expired.model_copy(deep=True)

            return current.model_copy(deep=True)

    def update_if_version(
        self, record: SessionRecord, expected_version: int
    ) -> SessionRecord:
        """Atomically update a session only when expected_version matches."""
        candidate = record.model_copy(deep=True)
        with self._repo_lock:
            current = self._records.get(candidate.session_id)
            if current is None:
                raise BackendError(
                    NormalizedErrorCode.INVALID_INPUT,
                    "Session was not found.",
                    retryable=False,
                    status_code=404,
                    details_redacted={"session_id": candidate.session_id},
                )
            if current.version != expected_version:
                raise BackendError(
                    NormalizedErrorCode.INVALID_INPUT,
                    "Session state changed concurrently; retry with the latest state.",
                    retryable=True,
                    status_code=409,
                    details_redacted={
                        "session_id": candidate.session_id,
                        "expected_version": expected_version,
                        "actual_version": current.version,
                    },
                )
            if candidate.version != expected_version + 1:
                raise BackendError(
                    NormalizedErrorCode.INTERNAL_ERROR,
                    "Session version progression invariant violated.",
                    retryable=False,
                    status_code=500,
                )
            self._records[candidate.session_id] = candidate
            return candidate.model_copy(deep=True)

    def get_idempotency_record(
        self, scope: str, key: str
    ) -> tuple[str, str] | None:
        """Return (session_id, fingerprint) recorded for an idempotency key, if any."""
        with self._repo_lock:
            return self._idempotency.get((scope, key))

    def save_idempotency_record(
        self, scope: str, key: str, session_id: str, fingerprint: str
    ) -> None:
        """Record an idempotency key binding."""
        with self._repo_lock:
            self._idempotency.setdefault((scope, key), (session_id, fingerprint))
