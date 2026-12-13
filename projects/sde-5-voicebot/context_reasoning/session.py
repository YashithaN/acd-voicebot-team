"""Consent-scoped ownership and invalidation for application-held context."""

from dataclasses import dataclass, field
import logging
from threading import Event, RLock
from weakref import WeakValueDictionary

from .schemas import ReasoningRequest, ScreenContext


_LOGGER = logging.getLogger(__name__)
_INVALIDATED = "[REVOKED]"


class ConsentRevokedError(RuntimeError):
    """Raised when capture or reasoning uses an inactive consent session."""


@dataclass(eq=False)
class ReasoningLease:
    generation: int
    request: ReasoningRequest
    cancelled: Event = field(default_factory=Event)


class ContextSession:
    """Track contexts and active requests for one consent lifecycle."""

    def __init__(self) -> None:
        self._lock = RLock()
        self._consented = False
        self._generation = 0
        self._contexts: WeakValueDictionary[int, ScreenContext] = (
            WeakValueDictionary()
        )
        self._active_requests: dict[int, ReasoningLease] = {}

    @property
    def consented(self) -> bool:
        with self._lock:
            return self._consented

    def grant_consent(self) -> int:
        """Start a fresh consent generation after an explicit caller action."""
        with self._lock:
            if not self._consented:
                self._generation += 1
                self._consented = True
            return self._generation

    def revoke_consent(self) -> None:
        """Invalidate application-owned contexts and active request snapshots."""
        with self._lock:
            self._consented = False
            self._generation += 1

            for context in self._contexts.values():
                self._invalidate_context(context)
            self._contexts.clear()

            for lease in self._active_requests.values():
                lease.cancelled.set()
                lease.request.question = _INVALIDATED
                self._invalidate_context(lease.request.context)
            self._active_requests.clear()

        _LOGGER.info("Capture consent revoked; application-held context invalidated")

    def require_consent(self) -> int:
        """Return the active generation or fail closed."""
        with self._lock:
            if not self._consented:
                raise ConsentRevokedError("Capture consent is not active.")
            return self._generation

    def assert_generation(self, generation: int) -> None:
        with self._lock:
            if not self._consented or generation != self._generation:
                raise ConsentRevokedError(
                    "Capture consent changed while processing context."
                )

    def register_context(
        self,
        context: ScreenContext,
        generation: int,
    ) -> ScreenContext:
        """Store a context only while its originating consent is still active."""
        with self._lock:
            if not self._consented or generation != self._generation:
                self._invalidate_context(context)
                raise ConsentRevokedError(
                    "Capture consent changed before context could be stored."
                )
            context._consent_session = self
            context._consent_generation = generation
            self._contexts[id(context)] = context
            return context

    def context_generation(self, context: ScreenContext) -> int:
        """Verify that a context object belongs to the active consent session."""
        with self._lock:
            if not self._consented or self._contexts.get(id(context)) is not context:
                raise ConsentRevokedError(
                    "Context is not active in this consent session."
                )
            return self._generation

    def register_derived_context(
        self,
        source: ScreenContext,
        derived: ScreenContext,
        generation: int,
    ) -> ScreenContext:
        """Track derived contexts and reject work racing with revocation."""
        with self._lock:
            if (
                not self._consented
                or generation != self._generation
                or self._contexts.get(id(source)) is not source
            ):
                self._invalidate_context(derived)
                raise ConsentRevokedError(
                    "Capture consent changed while building context."
                )
            derived._consent_session = self
            derived._consent_generation = generation
            self._contexts[id(derived)] = derived
            return derived

    def begin_reasoning(
        self,
        source_context: ScreenContext,
        request: ReasoningRequest,
    ) -> ReasoningLease:
        """Register a reasoning snapshot only for a currently stored context."""
        with self._lock:
            if (
                not self._consented
                or self._contexts.get(id(source_context)) is not source_context
            ):
                self._invalidate_request(request)
                raise ConsentRevokedError(
                    "Reasoning context is not active in this consent session."
                )
            lease = ReasoningLease(self._generation, request)
            self._active_requests[id(lease)] = lease
            return lease

    def assert_reasoning_active(self, lease: ReasoningLease) -> None:
        with self._lock:
            if (
                not self._consented
                or lease.generation != self._generation
                or lease.cancelled.is_set()
                or self._active_requests.get(id(lease)) is not lease
            ):
                raise ConsentRevokedError(
                    "Consent was revoked while reasoning was in progress."
                )

    def complete_reasoning(self, lease: ReasoningLease) -> None:
        """Commit a result only if its consent generation remains active."""
        with self._lock:
            self.assert_reasoning_active(lease)
            self._active_requests.pop(id(lease), None)

    def end_reasoning(self, lease: ReasoningLease) -> None:
        with self._lock:
            self._active_requests.pop(id(lease), None)

    @classmethod
    def _invalidate_context(cls, context: ScreenContext) -> None:
        context._invalidated = True
        context._consent_generation = -1
        for item in context.items:
            item.content = _INVALIDATED
            item.item_id = _INVALIDATED
            item.source.source_id = _INVALIDATED
        context.items.clear()
        context.context_id = _INVALIDATED
        context.frame_id = _INVALIDATED

    @classmethod
    def _invalidate_request(cls, request: ReasoningRequest) -> None:
        request.question = _INVALIDATED
        cls._invalidate_context(request.context)
