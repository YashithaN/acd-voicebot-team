import logging
import threading

from speech_to_text.adapter import SpeechToTextAdapter
from speech_to_text.accumulator import TranscriptAccumulator
from speech_to_text.redacted_logging import log_transcription_event
from speech_to_text.error_handler import (
    transcribe_with_retry,
    SpeechToTextError
)
from speech_to_text.schemas import (
    TranscriptEvent,
    current_timestamp_ms
)

logger = logging.getLogger(__name__)


class SpeechToTextOrchestrator:

    def __init__(self, provider: SpeechToTextAdapter):
        self.provider = provider

        self.accumulator = TranscriptAccumulator()
        self.session_accumulators = {}

        self.processed_chunks = set()
        self.active_cancellations = {}

        self.lock = threading.RLock()

    def _get_accumulator(self, session_id=None):

        if session_id is None:
            return self.accumulator

        if session_id not in self.session_accumulators:
            self.session_accumulators[session_id] = TranscriptAccumulator()

        return self.session_accumulators[session_id]

    def process_audio_chunk(self, audio_chunk: dict):

        chunk_id = audio_chunk.get("chunk_id", "unknown")
        session_id = audio_chunk.get("session_id")

        chunk_key = (session_id, chunk_id)

        cancellation_event = threading.Event()

        with self.lock:

            if chunk_key in self.processed_chunks:
                return []

            self.processed_chunks.add(chunk_key)

            self.active_cancellations[chunk_key] = cancellation_event

        accumulator = self._get_accumulator(session_id)

        try:

            events = transcribe_with_retry(
                self.provider,
                audio_chunk,
                timeout_seconds=5,
                max_retries=2,
                cancellation_event=cancellation_event
            )

            if cancellation_event.is_set():
                raise SpeechToTextError(
                    "Transcription cancelled",
                    "CANCELLED",
                    False
                )

            with self.lock:

                if cancellation_event.is_set():
                    raise SpeechToTextError(
                        "Transcription cancelled",
                        "CANCELLED",
                        False
                    )

                for event in events:
                    accumulator.add_event(event)
                    log_transcription_event(logger, event)

            return events

        except SpeechToTextError as error:

            error_event = TranscriptEvent(
                event_id=f"error-{session_id}-{chunk_id}",
                event_type="error",
                timestamp_ms=current_timestamp_ms(),
                error_code=error.error_code,
                message=str(error),
                retryable=error.retryable
            )

            accumulator.add_event(error_event)
            log_transcription_event(logger, error_event)

            return [error_event]

        except Exception:

            error_event = TranscriptEvent(
                event_id=f"error-{session_id}-{chunk_id}",
                event_type="error",
                timestamp_ms=current_timestamp_ms(),
                error_code="INTERNAL_ERROR",
                message="An unexpected transcription error occurred",
                retryable=False
            )

            accumulator.add_event(error_event)
            log_transcription_event(logger, error_event)

            return [error_event]

        finally:

            with self.lock:
                self.active_cancellations.pop(chunk_key, None)

    def cancel_transcription(self, chunk_id, session_id=None):

        chunk_key = (session_id, chunk_id)

        with self.lock:

            cancellation_event = self.active_cancellations.get(chunk_key)

            if cancellation_event is None:
                return False

            cancellation_event.set()
            return True

    def get_transcript(self, session_id=None):

        with self.lock:
            accumulator = self._get_accumulator(session_id)
            return accumulator.get_transcript()

    def get_segments(self, session_id=None):

        with self.lock:
            accumulator = self._get_accumulator(session_id)
            return accumulator.get_segments()