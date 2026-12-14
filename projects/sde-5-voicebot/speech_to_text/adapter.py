from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from threading import Event
from typing import List, Protocol

from audio.schemas import AudioChunk, AudioFormat
from speech_to_text.error_handler import TranscriptionCancelled

from speech_to_text.schemas import TranscriptEvent


class SpeechToTextAdapter(ABC):
    """
    Common interface for speech-to-text providers.
    """

    @abstractmethod
    def transcribe(self, audio_chunk: dict) -> List[TranscriptEvent]:
        """
        Convert an audio chunk into transcript events.
        """
        pass

@dataclass(frozen=True)
class RecognitionRequest:
    """One chunk of signed PCM16LE and its routing metadata."""

    audio: AudioChunk = field(repr=False)
    chunk_id: str
    session_id: str
    correlation_id: str


class RecognitionClient(Protocol):
    def recognize(
        self, request: RecognitionRequest, cancellation_event: Event
    ) -> list[TranscriptEvent]:
        """Map provider results to local events and honor cancellation."""
        ...


class ProviderAdapter(SpeechToTextAdapter):
    """Inject a recognition client without exposing credentials to the UI."""

    allow_mock_fallback = False

    def __init__(self, client: RecognitionClient):
        self.client = client

    def transcribe(self, audio_chunk: dict, cancellation_event: Event | None = None):
        cancel = cancellation_event or Event()
        if cancel.is_set():
            raise TranscriptionCancelled()
        if audio_chunk.get("audio_format") != AudioFormat(16000, 1, 2):
            raise ValueError("Expected 16 kHz mono PCM16LE")
        for key in ("chunk_id", "session_id", "correlation_id"):
            value = audio_chunk.get(key)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"Missing {key}")
        start = audio_chunk.get("start_ms")
        if type(start) is not int or start < 0:
            raise ValueError("Expected a non-negative start time")
        audio = AudioChunk(audio_chunk.get("audio_data"), start / 1000,
                           audio_chunk.get("sequence_number"), audio_chunk["audio_format"])
        request = RecognitionRequest(audio, audio_chunk["chunk_id"],
                                     audio_chunk["session_id"], audio_chunk["correlation_id"])
        events = self.client.recognize(request, cancel)
        if cancel.is_set():
            raise TranscriptionCancelled()
        if not isinstance(events, list) or not all(isinstance(e, TranscriptEvent) for e in events):
            raise TypeError("Expected a list of TranscriptEvent objects")
        return events
