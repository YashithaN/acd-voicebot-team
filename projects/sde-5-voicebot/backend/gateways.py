"""Module gateway interfaces and mock/unconfigured readiness adapters."""

from __future__ import annotations

from typing import Literal, Protocol, Sequence

from pydantic import BaseModel, ConfigDict

from audio.buffer import BoundedAudioBuffer
from audio.device import AudioDevice, MockAudioDevice, PermissionState
from audio.schemas import AudioFormat
from audio.vad import MockVAD, VoiceActivityDetector
from speech_to_text.adapter import SpeechToTextAdapter
from speech_to_text.fake_transcriber import FakeTranscriber
from speech_to_text.orchestrator import SpeechToTextOrchestrator
from speech_to_text.schemas import TranscriptEvent


class ComponentStatus(BaseModel):
    """Readiness status for an individual backend module or gateway."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    status: Literal["ready_mock", "awaiting_connection", "unavailable"]
    mode: Literal["mock", "unconfigured"]
    detail: str


class AudioGatewayProtocol(Protocol):
    """Gateway boundary for W1 audio devices, VAD, and buffering."""

    def list_devices(self) -> list[str]: ...

    def status(self) -> ComponentStatus: ...


class TranscriptionGatewayProtocol(Protocol):
    """Gateway boundary for W2 speech-to-text orchestration."""

    def transcribe_chunk(self, audio_chunk: dict) -> list[TranscriptEvent]: ...

    def status(self) -> ComponentStatus: ...


class ReasoningGatewayProtocol(Protocol):
    """Gateway boundary reserved for W3 context & reasoning integration."""

    def is_connected(self) -> bool: ...

    def status(self) -> ComponentStatus: ...


class WorkflowGatewayProtocol(Protocol):
    """Gateway boundary reserved for W4 workflow & approval integration."""

    def is_connected(self) -> bool: ...

    def status(self) -> ComponentStatus: ...


class MockAudioGateway:
    """Mock-mode gateway reusing W1 audio device, VAD, and buffer components."""

    def __init__(
        self,
        device: AudioDevice | None = None,
        vad: VoiceActivityDetector | None = None,
        buffer_capacity: int = 100,
    ) -> None:
        self._device = device or MockAudioDevice(
            devices=["Mock Microphone"],
            permission_state=PermissionState.GRANTED,
        )
        self._vad = vad or MockVAD()
        self._default_format = AudioFormat(sample_rate=16000, channels=1, sample_width=2)
        self._buffer_capacity = buffer_capacity

    def create_buffer(self) -> BoundedAudioBuffer:
        """Create a bounded buffer for audio chunk backpressure."""
        return BoundedAudioBuffer(capacity=self._buffer_capacity)

    def list_devices(self) -> list[str]:
        """Return available device names from the underlying AudioDevice."""
        return list(self._device.list_devices())

    def status(self) -> ComponentStatus:
        """Report mock readiness for the W1 audio gateway."""
        return ComponentStatus(
            status="ready_mock",
            mode="mock",
            detail="W1 MockAudioDevice, MockVAD, and BoundedAudioBuffer configured.",
        )


class MockTranscriptionGateway:
    """Mock-mode gateway reusing W2 SpeechToTextAdapter and SpeechToTextOrchestrator."""

    def __init__(self, adapter: SpeechToTextAdapter | None = None) -> None:
        self._adapter = adapter or FakeTranscriber()
        self._orchestrator = SpeechToTextOrchestrator(self._adapter)

    def transcribe_chunk(self, audio_chunk: dict) -> list[TranscriptEvent]:
        """Process one audio chunk dict via W2 SpeechToTextOrchestrator."""
        return self._orchestrator.process_audio_chunk(audio_chunk)

    def status(self) -> ComponentStatus:
        """Report mock readiness for the W2 transcription gateway."""
        return ComponentStatus(
            status="ready_mock",
            mode="mock",
            detail="W2 FakeTranscriber and SpeechToTextOrchestrator configured.",
        )


class UnconfiguredReasoningGateway:
    """Placeholder gateway until W3 context_reasoning is merged and wired."""

    def is_connected(self) -> bool:
        return False

    def status(self) -> ComponentStatus:
        return ComponentStatus(
            status="awaiting_connection",
            mode="unconfigured",
            detail="W3 context_reasoning integration is awaiting connection.",
        )


class UnconfiguredWorkflowGateway:
    """Placeholder gateway until W4 workflow is merged and wired."""

    def is_connected(self) -> bool:
        return False

    def status(self) -> ComponentStatus:
        return ComponentStatus(
            status="awaiting_connection",
            mode="unconfigured",
            detail="W4 workflow integration is awaiting connection.",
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
        return [name for name, item in statuses.items() if item.status == "ready_mock"]
