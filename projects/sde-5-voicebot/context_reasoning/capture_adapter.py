"""Opt-in processing for caller-supplied synthetic frame data only.

This module does not capture frames or access the operating system. Frame bytes
are processed in memory and are never written to disk.
"""

from dataclasses import dataclass
import math
from threading import RLock
from typing import Protocol
from weakref import WeakValueDictionary

from .schemas import ContextItem, ScreenContext, SourceReference


class CaptureError(ValueError):
    """Raised when synthetic frame processing is disabled or invalid."""


@dataclass(frozen=True)
class CaptureConfig:
    """Limits for synthetic frame processing; processing is disabled by default."""

    enabled: bool = False
    sample_interval_seconds: float = 1.0
    max_frame_bytes: int = 1_000_000
    max_frame_age_seconds: float = 30.0

    def __post_init__(self) -> None:
        if not isinstance(self.enabled, bool):
            raise CaptureError("Capture enabled must be a boolean.")
        if (
            not isinstance(self.sample_interval_seconds, (int, float))
            or isinstance(self.sample_interval_seconds, bool)
            or not math.isfinite(self.sample_interval_seconds)
            or self.sample_interval_seconds <= 0
        ):
            raise CaptureError("Sampling interval must be a positive finite number.")
        if (
            not isinstance(self.max_frame_bytes, int)
            or isinstance(self.max_frame_bytes, bool)
            or self.max_frame_bytes <= 0
        ):
            raise CaptureError("Maximum frame size must be a positive integer.")
        if (
            not isinstance(self.max_frame_age_seconds, (int, float))
            or isinstance(self.max_frame_age_seconds, bool)
            or not math.isfinite(self.max_frame_age_seconds)
            or self.max_frame_age_seconds <= 0
        ):
            raise CaptureError("Maximum frame age must be a positive finite number.")


class VisionAdapter(Protocol):
    """Interface for extracting context items from synthetic frame bytes."""

    def process(self, frame_data: bytes, frame_id: str) -> list[ContextItem]:
        """Return context items inferred from an in-memory frame."""


class MockVisionAdapter:
    """Return deterministic synthetic OCR-like output without image processing."""

    def __init__(self, recognized_text: str = "Synthetic frame content") -> None:
        if not recognized_text.strip():
            raise ValueError("Recognized text must not be empty.")
        self.recognized_text = recognized_text

    def process(self, frame_data: bytes, frame_id: str) -> list[ContextItem]:
        """Create one synthetic context item; frame data is never persisted."""
        if not frame_data:
            raise CaptureError("Synthetic frame data cannot be empty.")

        return [
            ContextItem(
                item_id=f"{frame_id}-item-001",
                content=self.recognized_text,
                content_type="text",
                source=SourceReference(
                    source_id=frame_id,
                    source_type="synthetic_frame",
                    trust_level="untrusted",
                ),
                confidence=0.9,
            )
        ]


class OptInCaptureAdapter:
    """Rate-limit and size-check explicitly opted-in synthetic frame input."""

    def __init__(
        self,
        vision_adapter: VisionAdapter,
        config: CaptureConfig | None = None,
    ) -> None:
        self.config = config or CaptureConfig()
        self.vision_adapter = vision_adapter
        self._lock = RLock()
        self._opted_in = False
        self._consent_generation = 0
        self._last_sample_timestamp: float | None = None
        self._latest_frame_timestamp: float | None = None
        self._seen_frame_ids: set[str] = set()
        self._issued_contexts: WeakValueDictionary[int, ScreenContext] = (
            WeakValueDictionary()
        )

    @property
    def consented(self) -> bool:
        """Return whether explicit capture consent is currently active."""
        with self._lock:
            return self._opted_in

    @property
    def consent_generation(self) -> int:
        """Return the current monotonic consent session generation."""
        with self._lock:
            return self._consent_generation

    def opt_in(self) -> None:
        """Record explicit caller consent for synthetic frame processing."""
        with self._lock:
            if not self._opted_in:
                self._opted_in = True
                self._consent_generation += 1

    def opt_out(self) -> None:
        """Clear consent, reset tracking, and invalidate all pending contexts."""
        with self._lock:
            self._opted_in = False
            self._consent_generation += 1
            self._last_sample_timestamp = None
            self._latest_frame_timestamp = None
            self._seen_frame_ids.clear()
            for context in list(self._issued_contexts.values()):
                self._invalidate_context(context)
            self._issued_contexts.clear()

    def is_context_active(self, context: ScreenContext) -> bool:
        """Check whether a context belongs to the active consent session."""
        with self._lock:
            return (
                self._opted_in
                and not context._invalidated
                and context._consent_session is self
                and context._consent_generation == self._consent_generation
            )

    def register_derived_context(
        self,
        source: ScreenContext,
        derived: ScreenContext,
    ) -> ScreenContext:
        """Bind a derived context to the same active consent session as its source."""
        with self._lock:
            if not self.is_context_active(source):
                self._invalidate_context(derived)
                raise CaptureError(
                    "Cannot build context because capture consent was withdrawn."
                )
            derived._consent_session = self
            derived._consent_generation = self._consent_generation
            derived._invalidated = False
            self._issued_contexts[id(derived)] = derived
            return derived

    @staticmethod
    def _invalidate_context(context: ScreenContext) -> None:
        context._invalidated = True
        context._consent_generation = -1
        context.items.clear()

    def process_frame(
        self,
        frame_data: bytes,
        frame_id: str,
        timestamp: float,
    ) -> ScreenContext | None:
        """Process a due synthetic frame, or return ``None`` when sampled out."""
        with self._lock:
            if not self.config.enabled:
                raise CaptureError("Synthetic frame processing is disabled.")
            if not self._opted_in:
                raise CaptureError("Explicit opt-in is required before processing frames.")
            if not isinstance(frame_data, bytes) or not frame_data:
                raise CaptureError("Frame data must be non-empty bytes.")
            if len(frame_data) > self.config.max_frame_bytes:
                raise CaptureError("Frame data exceeds the configured size limit.")
            if not isinstance(frame_id, str) or not frame_id.strip():
                raise CaptureError("Frame ID must not be empty.")
            if (
                not isinstance(timestamp, (int, float))
                or isinstance(timestamp, bool)
                or not math.isfinite(timestamp)
                or timestamp < 0
            ):
                raise CaptureError("Timestamp must be finite and non-negative.")

            if frame_id in self._seen_frame_ids:
                raise CaptureError(
                    "Duplicate frame ID is not allowed within the current consent session."
                )

            if (
                self._latest_frame_timestamp is not None
                and self._latest_frame_timestamp - float(timestamp)
                > self.config.max_frame_age_seconds
            ):
                raise CaptureError("Frame is stale relative to the latest frame timestamp.")

            if (
                self._last_sample_timestamp is not None
                and timestamp < self._last_sample_timestamp
            ):
                raise CaptureError(
                    "Timestamp must not be less than the last sampled timestamp."
                )

            if (
                self._last_sample_timestamp is not None
                and timestamp - self._last_sample_timestamp
                < self.config.sample_interval_seconds
            ):
                self._seen_frame_ids.add(frame_id)
                self._latest_frame_timestamp = (
                    float(timestamp)
                    if self._latest_frame_timestamp is None
                    else max(self._latest_frame_timestamp, float(timestamp))
                )
                return None

            generation = self._consent_generation

        items = self.vision_adapter.process(frame_data, frame_id)

        with self._lock:
            if not self._opted_in or self._consent_generation != generation:
                raise CaptureError(
                    "Consent was withdrawn while processing the synthetic frame."
                )
            if frame_id in self._seen_frame_ids:
                raise CaptureError(
                    "Duplicate frame ID is not allowed within the current consent session."
                )
            self._seen_frame_ids.add(frame_id)
            self._latest_frame_timestamp = (
                float(timestamp)
                if self._latest_frame_timestamp is None
                else max(self._latest_frame_timestamp, float(timestamp))
            )
            self._last_sample_timestamp = float(timestamp)
            context = ScreenContext(
                context_id=f"context-{frame_id}",
                frame_id=frame_id,
                items=items,
                capture_enabled=False,
            )
            context._consent_session = self
            context._consent_generation = generation
            context._invalidated = False
            self._issued_contexts[id(context)] = context
            return context