import threading

from concurrent.futures import ThreadPoolExecutor

from speech_to_text.orchestrator import SpeechToTextOrchestrator
from speech_to_text.schemas import TranscriptSegment, TranscriptEvent


class CancellationTestProvider:

    def __init__(self):
        self.started = threading.Event()

    def transcribe(self, audio_chunk, cancellation_event=None):
        chunk_id = audio_chunk["chunk_id"]
        session_id = audio_chunk["session_id"]
        sequence = audio_chunk["sequence_number"]

        if chunk_id == "slow-chunk":
            self.started.set()
            cancellation_event.wait(timeout=5)

        segment = TranscriptSegment(
            segment_id=f"segment-{chunk_id}",
            chunk_id=chunk_id,
            sequence_number=sequence,
            start_ms=sequence * 1000,
            end_ms=(sequence + 1) * 1000,
            text=f"Transcript {chunk_id}",
            confidence=0.95,
            is_final=True,
            language="en-IN",
           
        )

        return [
            TranscriptEvent(
                event_id=f"event-{chunk_id}",
                event_type="transcript",
                timestamp_ms=(sequence + 1) * 1000,
                segment=segment,
                
            )
        ]


def create_chunk(chunk_id, session_id, sequence):
    return {
        "chunk_id": chunk_id,
        "session_id": session_id,
        "sequence_number": sequence,
        "start_ms": sequence * 1000,
        "end_ms": (sequence + 1) * 1000,
        "audio_data": b"synthetic audio data",
    }


def test_cancellation_preserves_previously_finalized_segments():
    provider = CancellationTestProvider()
    orchestrator = SpeechToTextOrchestrator(provider)

    orchestrator.process_audio_chunk(
        create_chunk("completed-chunk", "session-A", 0)
    )

    previous_transcript = orchestrator.get_transcript("session-A")

    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(
            orchestrator.process_audio_chunk,
            create_chunk("slow-chunk", "session-A", 1),
        )

        assert provider.started.wait(timeout=2)

        assert orchestrator.cancel_transcription(
            "slow-chunk", "session-A"
        ) is True

        events = future.result(timeout=3)

    assert events[0].error_code == "CANCELLED"
    assert orchestrator.get_transcript("session-A") == previous_transcript
    assert len(orchestrator.get_segments("session-A")) == 1


def test_cancelled_chunk_does_not_add_late_transcript():
    provider = CancellationTestProvider()
    orchestrator = SpeechToTextOrchestrator(provider)

    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(
            orchestrator.process_audio_chunk,
            create_chunk("slow-chunk", "session-A", 0),
        )

        assert provider.started.wait(timeout=2)

        assert orchestrator.cancel_transcription(
            "slow-chunk", "session-A"
        ) is True

        events = future.result(timeout=3)

    assert events[0].event_type == "error"
    assert events[0].error_code == "CANCELLED"
    assert orchestrator.get_segments("session-A") == []


def test_cancelling_one_session_does_not_affect_another():
    provider = CancellationTestProvider()
    orchestrator = SpeechToTextOrchestrator(provider)

    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(
            orchestrator.process_audio_chunk,
            create_chunk("slow-chunk", "session-A", 0),
        )

        assert provider.started.wait(timeout=2)

        assert orchestrator.cancel_transcription(
            "slow-chunk", "session-A"
        ) is True

        other_events = orchestrator.process_audio_chunk(
            create_chunk("fast-chunk", "session-B", 0)
        )

        cancelled_events = future.result(timeout=3)

    assert cancelled_events[0].error_code == "CANCELLED"
    assert other_events[0].event_type == "transcript"

    assert orchestrator.get_segments("session-A") == []
    assert len(orchestrator.get_segments("session-B")) == 1
