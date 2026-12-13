"""Module gateway interfaces, W1/W2 adapters, and W3/W4 mock-fallback adapters."""

from __future__ import annotations

from dataclasses import dataclass
import logging
from threading import RLock
from typing import Any, Literal, Protocol, Sequence

from pydantic import BaseModel, ConfigDict

from audio.buffer import BoundedAudioBuffer
from audio.device import AudioDevice, MockAudioDevice, PermissionState
from audio.schemas import AudioChunk, AudioFormat
from audio.vad import MockVAD, VoiceActivityDetector
from backend.errors import BackendError, NormalizedErrorCode
from speech_to_text.adapter import SpeechToTextAdapter
from speech_to_text.error_handler import SpeechToTextError
from speech_to_text.fake_transcriber import FakeTranscriber
from speech_to_text.orchestrator import SpeechToTextOrchestrator
from speech_to_text.preprocessing import preprocess_audio
from speech_to_text.schemas import TranscriptEvent


_LOGGER = logging.getLogger("voicebot.backend")


class ComponentStatus(BaseModel):
    """Readiness status for an individual backend module or gateway."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    status: Literal[
        "ready_mock", "ready_connected", "awaiting_connection", "unavailable"
    ]
    mode: Literal["mock", "production", "unconfigured"]
    detail: str
    connected: bool = False
    mock_fallback_available: bool = False


@dataclass(frozen=True)
class AudioGatewayResult:
    """Result from W1 audio validation, buffering, and VAD evaluation."""

    accepted: bool
    dropped_chunks: int
    vad_speech_detected: bool
    chunk: AudioChunk


class ReasoningGatewayOutput(BaseModel):
    """Lightweight W5 gateway output (does not duplicate W3 schemas)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    session_id: str
    request_id: str
    correlation_id: str
    summary: str
    suggested_action: str
    confidence: float
    context_opt_in: bool
    integration_mode: Literal["mock", "mock_fallback", "connected"]


class WorkflowGatewayOutput(BaseModel):
    """Lightweight W5 gateway output (does not duplicate W4 schemas)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    session_id: str
    request_id: str
    correlation_id: str
    proposal_id: str
    action_name: str
    approval_required: bool
    approval_status: Literal["pending", "approved", "not_required"]
    executed: bool
    integration_mode: Literal["mock", "mock_fallback", "connected"]


class AudioGatewayProtocol(Protocol):
    """Gateway boundary for W1 audio devices, VAD, and buffering."""

    def list_devices(self) -> list[str]: ...

    def ingest_chunk(
        self,
        *,
        session_id: str,
        request_id: str,
        correlation_id: str,
        audio_bytes: bytes,
        sample_rate: int,
        channels: int,
        sample_width: int,
        sequence_id: int,
        timestamp: float,
        audio_level: float,
        duration_ms: int,
    ) -> AudioGatewayResult: ...

    def status(self) -> ComponentStatus: ...


class TranscriptionGatewayProtocol(Protocol):
    """Gateway boundary for W2 speech-to-text orchestration."""

    def transcribe_chunk(self, audio_chunk: dict) -> list[TranscriptEvent]: ...

    def transcribe_audio_chunk(
        self,
        *,
        session_id: str,
        request_id: str,
        correlation_id: str,
        chunk_id: str,
        chunk: AudioChunk,
        start_ms: int,
        end_ms: int,
    ) -> list[TranscriptEvent]: ...

    def status(self) -> ComponentStatus: ...


class ReasoningGatewayProtocol(Protocol):
    """Gateway boundary reserved for W3 context & reasoning integration."""

    def is_connected(self) -> bool: ...

    def reason(
        self,
        *,
        session_id: str,
        request_id: str,
        correlation_id: str,
        transcript_text: str,
        context_opt_in: bool = False,
    ) -> ReasoningGatewayOutput: ...

    def status(self) -> ComponentStatus: ...


class WorkflowGatewayProtocol(Protocol):
    """Gateway boundary reserved for W4 workflow & approval integration."""

    def is_connected(self) -> bool: ...

    def propose_action(
        self,
        *,
        session_id: str,
        request_id: str,
        correlation_id: str,
        suggested_action: str,
        confidence: float,
        auto_approve_mock: bool = False,
    ) -> WorkflowGatewayOutput: ...

    def status(self) -> ComponentStatus: ...


class MockAudioGateway:
    """Mock-mode gateway reusing W1 audio device, VAD, and buffer components."""

    def __init__(
        self,
        device: AudioDevice | None = None,
        vad: VoiceActivityDetector | None = None,
        buffer_capacity: int = 100,
    ) -> None:
        self._lock = RLock()
        self._device = device or MockAudioDevice(
            devices=["Mock Microphone"],
            permission_state=PermissionState.GRANTED,
        )
        self._vad_template = vad
        self._buffer_capacity = buffer_capacity
        self._session_buffers: dict[str, BoundedAudioBuffer] = {}
        self._session_vads: dict[str, VoiceActivityDetector] = {}

    def create_buffer(self) -> BoundedAudioBuffer:
        """Create a bounded buffer for audio chunk backpressure."""
        return BoundedAudioBuffer(capacity=self._buffer_capacity)

    def _get_session_components(
        self, session_id: str
    ) -> tuple[BoundedAudioBuffer, VoiceActivityDetector]:
        with self._lock:
            buf = self._session_buffers.get(session_id)
            if buf is None:
                buf = BoundedAudioBuffer(capacity=self._buffer_capacity)
                self._session_buffers[session_id] = buf
            vad = self._session_vads.get(session_id)
            if vad is None:
                vad = self._vad_template or MockVAD()
                self._session_vads[session_id] = vad
            return buf, vad

    def list_devices(self) -> list[str]:
        """Return available device names from the underlying AudioDevice."""
        return list(self._device.list_devices())

    def ingest_chunk(
        self,
        *,
        session_id: str,
        request_id: str,
        correlation_id: str,
        audio_bytes: bytes,
        sample_rate: int,
        channels: int,
        sample_width: int,
        sequence_id: int,
        timestamp: float,
        audio_level: float,
        duration_ms: int,
    ) -> AudioGatewayResult:
        """Validate PCM chunk using W1 schemas, buffer it, and evaluate MockVAD."""
        audio_format = AudioFormat(
            sample_rate=sample_rate,
            channels=channels,
            sample_width=sample_width,
        )
        chunk = AudioChunk(
            data=audio_bytes,
            timestamp=timestamp,
            sequence_id=sequence_id,
            audio_format=audio_format,
        )
        buf, vad = self._get_session_components(session_id)
        with self._lock:
            accepted = buf.add(chunk)
            speech_detected = vad.process(audio_level=audio_level, duration_ms=duration_ms)
            dropped = buf.dropped_chunks

        _LOGGER.info(
            "Audio gateway processed chunk",
            extra={
                "request_id": request_id,
                "correlation_id": correlation_id,
                "extra_data": {
                    "session_id": session_id,
                    "sequence_id": sequence_id,
                    "accepted": accepted,
                    "vad_speech_detected": speech_detected,
                },
            },
        )
        return AudioGatewayResult(
            accepted=accepted,
            dropped_chunks=dropped,
            vad_speech_detected=speech_detected,
            chunk=chunk,
        )

    def status(self) -> ComponentStatus:
        """Report mock readiness for the W1 audio gateway."""
        return ComponentStatus(
            status="ready_mock",
            mode="mock",
            detail="W1 MockAudioDevice, MockVAD, and BoundedAudioBuffer configured.",
            connected=False,
            mock_fallback_available=True,
        )


class MockTranscriptionGateway:
    """Mock-mode gateway reusing W2 SpeechToTextAdapter and SpeechToTextOrchestrator."""

    def __init__(self, adapter: SpeechToTextAdapter | None = None) -> None:
        self._lock = RLock()
        self._adapter = adapter or FakeTranscriber()
        self._default_orchestrator = SpeechToTextOrchestrator(self._adapter)
        self._session_orchestrators: dict[str, SpeechToTextOrchestrator] = {}

    def _orchestrator_for(self, session_id: str) -> SpeechToTextOrchestrator:
        with self._lock:
            orch = self._session_orchestrators.get(session_id)
            if orch is None:
                orch = SpeechToTextOrchestrator(self._adapter)
                self._session_orchestrators[session_id] = orch
            return orch

    def transcribe_chunk(self, audio_chunk: dict) -> list[TranscriptEvent]:
        """Process one audio chunk dict via W2 SpeechToTextOrchestrator."""
        return self._default_orchestrator.process_audio_chunk(audio_chunk)

    def transcribe_audio_chunk(
        self,
        *,
        session_id: str,
        request_id: str,
        correlation_id: str,
        chunk_id: str,
        chunk: AudioChunk,
        start_ms: int,
        end_ms: int,
    ) -> list[TranscriptEvent]:
        """Adapt W1 AudioChunk into W2 STT orchestrator without schema duplication."""
        pcm_data = chunk.data
        if chunk.audio_format.channels == 1 and chunk.audio_format.sample_width == 2:
            pcm_data = preprocess_audio(
                audio_data=chunk.data,
                source_sample_rate=chunk.audio_format.sample_rate,
                target_sample_rate=16000,
            )

        stt_input = {
            "chunk_id": chunk_id,
            "sequence_number": chunk.sequence_id,
            "start_ms": start_ms,
            "end_ms": end_ms,
            "audio_data": pcm_data,
        }
        orchestrator = self._orchestrator_for(session_id)
        with self._lock:
            events = orchestrator.process_audio_chunk(stt_input)

        for event in events:
            if event.event_type == "error":
                raise SpeechToTextError(
                    event.message or "Transcription provider failed",
                    event.error_code or "PROVIDER_ERROR",
                    bool(event.retryable),
                )

        _LOGGER.info(
            "Transcription gateway produced events",
            extra={
                "request_id": request_id,
                "correlation_id": correlation_id,
                "extra_data": {
                    "session_id": session_id,
                    "chunk_id": chunk_id,
                    "event_count": len(events),
                },
            },
        )
        return events

    def status(self) -> ComponentStatus:
        """Report mock readiness for the W2 transcription gateway."""
        return ComponentStatus(
            status="ready_mock",
            mode="mock",
            detail="W2 FakeTranscriber and SpeechToTextOrchestrator configured.",
            connected=False,
            mock_fallback_available=True,
        )


def _deterministic_mock_reasoning(
    *,
    session_id: str,
    request_id: str,
    correlation_id: str,
    transcript_text: str,
    context_opt_in: bool,
    integration_mode: Literal["mock", "mock_fallback"],
) -> ReasoningGatewayOutput:
    lowered = transcript_text.lower()
    if "reminder" in lowered or "schedule" in lowered or "deadline" in lowered:
        action = "create_study_reminder"
        summary = "Mock reasoning identified a study reminder request."
    else:
        action = "lookup_academic_notes"
        summary = "Mock reasoning identified an academic notes lookup."
    return ReasoningGatewayOutput(
        session_id=session_id,
        request_id=request_id,
        correlation_id=correlation_id,
        summary=summary,
        suggested_action=action,
        confidence=0.9 if transcript_text.strip() else 0.0,
        context_opt_in=context_opt_in,
        integration_mode=integration_mode,
    )


def _deterministic_mock_workflow(
    *,
    session_id: str,
    request_id: str,
    correlation_id: str,
    suggested_action: str,
    confidence: float,
    auto_approve_mock: bool,
    integration_mode: Literal["mock", "mock_fallback"],
) -> WorkflowGatewayOutput:
    if confidence <= 0.0:
        raise BackendError(
            NormalizedErrorCode.INVALID_INPUT,
            "Cannot propose workflow without reasoning confidence.",
            retryable=False,
            status_code=400,
        )
    consequential = suggested_action == "create_study_reminder"
    if consequential and not auto_approve_mock:
        approval_status: Literal["pending", "approved", "not_required"] = "pending"
        executed = False
    elif consequential:
        approval_status = "approved"
        executed = True
    else:
        approval_status = "not_required"
        executed = True

    return WorkflowGatewayOutput(
        session_id=session_id,
        request_id=request_id,
        correlation_id=correlation_id,
        proposal_id=f"prop-{request_id}",
        action_name=suggested_action,
        approval_required=consequential,
        approval_status=approval_status,
        executed=executed,
        integration_mode=integration_mode,
    )


class MockReasoningGateway:
    """Explicit deterministic mock reasoning adapter for testing or mock wiring."""

    def is_connected(self) -> bool:
        return False

    def reason(
        self,
        *,
        session_id: str,
        request_id: str,
        correlation_id: str,
        transcript_text: str,
        context_opt_in: bool = False,
    ) -> ReasoningGatewayOutput:
        return _deterministic_mock_reasoning(
            session_id=session_id,
            request_id=request_id,
            correlation_id=correlation_id,
            transcript_text=transcript_text,
            context_opt_in=context_opt_in,
            integration_mode="mock",
        )

    def status(self) -> ComponentStatus:
        return ComponentStatus(
            status="ready_mock",
            mode="mock",
            detail="Deterministic mock reasoning gateway active (W3 not connected).",
            connected=False,
            mock_fallback_available=True,
        )


class MockWorkflowGateway:
    """Explicit deterministic mock workflow adapter for testing or mock wiring."""

    def is_connected(self) -> bool:
        return False

    def propose_action(
        self,
        *,
        session_id: str,
        request_id: str,
        correlation_id: str,
        suggested_action: str,
        confidence: float,
        auto_approve_mock: bool = False,
    ) -> WorkflowGatewayOutput:
        return _deterministic_mock_workflow(
            session_id=session_id,
            request_id=request_id,
            correlation_id=correlation_id,
            suggested_action=suggested_action,
            confidence=confidence,
            auto_approve_mock=auto_approve_mock,
            integration_mode="mock",
        )

    def status(self) -> ComponentStatus:
        return ComponentStatus(
            status="ready_mock",
            mode="mock",
            detail="Deterministic mock workflow gateway active (W4 not connected).",
            connected=False,
            mock_fallback_available=True,
        )


class UnconfiguredReasoningGateway:
    """Placeholder until W3 context_reasoning is merged; executes mock fallback only."""

    def is_connected(self) -> bool:
        return False

    def reason(
        self,
        *,
        session_id: str,
        request_id: str,
        correlation_id: str,
        transcript_text: str,
        context_opt_in: bool = False,
    ) -> ReasoningGatewayOutput:
        return _deterministic_mock_reasoning(
            session_id=session_id,
            request_id=request_id,
            correlation_id=correlation_id,
            transcript_text=transcript_text,
            context_opt_in=context_opt_in,
            integration_mode="mock_fallback",
        )

    def status(self) -> ComponentStatus:
        return ComponentStatus(
            status="awaiting_connection",
            mode="unconfigured",
            detail="W3 context_reasoning integration is awaiting connection (mock fallback available).",
            connected=False,
            mock_fallback_available=True,
        )


class UnconfiguredWorkflowGateway:
    """Placeholder until W4 workflow is merged; executes mock fallback only."""

    def is_connected(self) -> bool:
        return False

    def propose_action(
        self,
        *,
        session_id: str,
        request_id: str,
        correlation_id: str,
        suggested_action: str,
        confidence: float,
        auto_approve_mock: bool = False,
    ) -> WorkflowGatewayOutput:
        return _deterministic_mock_workflow(
            session_id=session_id,
            request_id=request_id,
            correlation_id=correlation_id,
            suggested_action=suggested_action,
            confidence=confidence,
            auto_approve_mock=auto_approve_mock,
            integration_mode="mock_fallback",
        )

    def status(self) -> ComponentStatus:
        return ComponentStatus(
            status="awaiting_connection",
            mode="unconfigured",
            detail="W4 workflow integration is awaiting connection (mock fallback available).",
            connected=False,
            mock_fallback_available=True,
        )


class GatewayRegistry:
    """Holds all module gateways and aggregates their readiness status."""

    def __init__(
        self,
        audio: AudioGatewayProtocol | None = None,
        transcription: TranscriptionGatewayProtocol | None = None,
        reasoning: ReasoningGatewayProtocol | None = None,
        workflow: WorkflowGatewayProtocol | None = None,
        buffer_capacity: int = 100,
    ) -> None:
        self.audio = audio or MockAudioGateway(buffer_capacity=buffer_capacity)
        self.transcription = transcription or MockTranscriptionGateway()
        self.reasoning = reasoning or UnconfiguredReasoningGateway()
        self.workflow = workflow or UnconfiguredWorkflowGateway()

    def component_statuses(self) -> dict[str, ComponentStatus]:
        """Return readiness status keyed by module name."""
        return {
            "audio": self.audio.status(),
            "transcription": self.transcription.status(),
            "reasoning": self.reasoning.status(),
            "workflow": self.workflow.status(),
        }

    def list_ready_components(self, statuses: dict[str, ComponentStatus]) -> Sequence[str]:
        return [
            name
            for name, item in statuses.items()
            if item.status in {"ready_mock", "ready_connected"}
        ]
