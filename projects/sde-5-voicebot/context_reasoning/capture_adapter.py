"""Opt-in processing for caller-supplied synthetic frame data only.

This module does not capture frames or access the operating system. Frame bytes
are processed in memory and are never written to disk.
"""

from dataclasses import dataclass
import math
from threading import Lock
from typing import Protocol

from .privacy import redact_screen_context, redact_sensitive_text
from .schemas import ContextItem, ScreenContext, SourceReference
from .session import ConsentRevokedError, ContextSession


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
        self.recognized_text = redact_sensitive_text(recognized_text)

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
        session: ContextSession | None = None,
    ) -> None:
        self.config = config or CaptureConfig()
        self.vision_adapter = vision_adapter
        self.session = session if session is not None else ContextSession()
        self._state_lock = Lock()
        self._processing_lock = Lock()
        self._consent_generation: int | None = None
        self._last_sample_timestamp: float | None = None
        self._latest_frame_timestamp: float | None = None
        self._seen_frame_ids: set[str] = set()

    @property
    def consented(self) -> bool:
        """Return whether explicit capture consent is currently active."""
        return self.session.consented

    @property
    def consent_generation(self) -> int | None:
        """Return the active consent session generation, if consented."""
        with self._state_lock:
            return self._consent_generation

    def opt_in(self) -> None:
        """Record explicit caller consent for synthetic frame processing."""
        generation = self.session.grant_consent()
        with self._state_lock:
            if generation != self._consent_generation:
                self._reset_bookkeeping()
                self._consent_generation = generation

    def opt_out(self) -> None:
        """Revoke consent, invalidate issued contexts, and reset frame tracking."""
        self.session.revoke_consent()
        with self._state_lock:
            self._reset_bookkeeping()
            self._consent_generation = None

    def _reset_bookkeeping(self) -> None:
        self._last_sample_timestamp = None
        self._latest_frame_timestamp = None
        self._seen_frame_ids.clear()

    def process_frame(
        self,
        frame_data: bytes,
        frame_id: str,
        timestamp: float,
    ) -> ScreenContext | None:
        """Process a due synthetic frame, or return ``None`` when sampled out."""
        with self._processing_lock:
            return self._process_frame(frame_data, frame_id, timestamp)

    def _process_frame(
        self,
        frame_data: bytes,
        frame_id: str,
        timestamp: float,
    ) -> ScreenContext | None:
        if not self.config.enabled:
            raise CaptureError("Synthetic frame processing is disabled.")
        try:
            generation = self.session.require_consent()
        except ConsentRevokedError:
            raise CaptureError(
                "Explicit opt-in is required before processing frames."
            ) from None
        if not isinstance(frame_data, bytes) or not frame_data:
            raise CaptureError("Frame data must be non-empty bytes.")
        if len(frame_data) > self.config.max_frame_bytes:
            raise CaptureError("Frame data exceeds the configured size limit.")
        if not isinstance(frame_id, str) or not frame_id.strip():
            raise CaptureError("Frame ID must not be empty.")
        frame_id = redact_sensitive_text(frame_id)
        if (
            not isinstance(timestamp, (int, float))
            or isinstance(timestamp, bool)
            or not math.isfinite(timestamp)
            or timestamp < 0
        ):
            raise CaptureError("Timestamp must be finite and non-negative.")

        with self._state_lock:
            self.session.assert_generation(generation)
            if self._consent_generation != generation:
                self._reset_bookkeeping()
                self._consent_generation = generation

            if frame_id in self._seen_frame_ids:
                raise CaptureError(
                    "Duplicate frame ID is not allowed within the current consent session."
                )

            if (
                self._latest_frame_timestamp is not None
                and self._latest_frame_timestamp - float(timestamp)
                > self.config.max_frame_age_seconds
            ):
                raise CaptureError(
                    "Frame is stale relative to the latest frame timestamp."
                )

            if (
                self._last_sample_timestamp is not None
                and timestamp < self._last_sample_timestamp
            ):
                raise CaptureError(
                    "Timestamp must not be less than the last sampled timestamp."
                )

            self._seen_frame_ids.add(frame_id)
            if self._latest_frame_timestamp is None:
                self._latest_frame_timestamp = float(timestamp)
            else:
                self._latest_frame_timestamp = max(
                    self._latest_frame_timestamp,
                    float(timestamp),
                )

            if (
                self._last_sample_timestamp is not None
                and timestamp - self._last_sample_timestamp
                < self.config.sample_interval_seconds
            ):
                return None

        self.session.assert_generation(generation)
        items = self.vision_adapter.process(frame_data, frame_id)
        context = ScreenContext(
            context_id=f"context-{frame_id}",
            frame_id=frame_id,
            items=items,
            capture_enabled=False,
        )
        context = redact_screen_context(context)
        self.session.register_context(context, generation)
        with self._state_lock:
            self.session.assert_generation(generation)
            self._last_sample_timestamp = float(timestamp)
        return context
