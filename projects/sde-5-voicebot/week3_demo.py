"""
Week 3 demo: speech events and shared W2 transcription integration.

Uses deterministic mock audio and the shared FakeTranscriber.
No physical microphone or external API is required.
"""

from audio.events import SpeechEventType
from audio.pipeline import AudioEventPipeline
from audio.schemas import AudioChunk, AudioFormat
from audio.vad import MockVAD

from speech_to_text.audio_bridge import AudioToSpeechBridge
from speech_to_text.fake_transcriber import FakeTranscriber
from speech_to_text.orchestrator import SpeechToTextOrchestrator


def main():
    print("=" * 60)
    print("WEEK 3 - SHARED SPEECH-TO-TEXT INTEGRATION DEMO")
    print("=" * 60)

    session_id = "demo-session-001"
    correlation_id = "demo-correlation-001"

    audio_format = AudioFormat(
        sample_rate=16000,
        channels=1,
        sample_width=2,
    )

    pipeline = AudioEventPipeline(
        vad=MockVAD(
            threshold=0.5,
            min_speech_duration_ms=300,
        ),
        session_id=session_id,
        correlation_id=correlation_id,
    )

    # Use the shared W2 transcription implementation.
    orchestrator = SpeechToTextOrchestrator(
        provider=FakeTranscriber()
    )

    bridge = AudioToSpeechBridge(
        orchestrator=orchestrator,
        session_id=session_id,
    )

    transcript_events = []

    # Four deterministic 300 ms mock audio chunks.
    for sequence_id in range(4):
        chunk = AudioChunk(
            data=b"\x00\x01" * 4800,
            timestamp=sequence_id * 0.3,
            sequence_id=sequence_id,
            audio_format=audio_format,
        )

        print(f"\n[CAPTURE] Processing chunk #{sequence_id}")

        speech_events = pipeline.process_chunk(
            chunk=chunk,
            audio_level=0.8,
            duration_ms=300,
        )

        for speech_event in speech_events:
            print(
                f"[EVENT] {speech_event.event_type.value} | "
                f"Session: {speech_event.session_id}"
            )

            results = bridge.process_speech_event(speech_event)

            for result in results:
                transcript_events.append(result)

                if (
                    result.event_type == "transcript"
                    and result.segment is not None
                ):
                    print(
                        f"[TRANSCRIPTION] {result.segment.text}"
                    )
                elif result.event_type == "error":
                    print(
                        f"[TRANSCRIPTION ERROR] "
                        f"{result.error_code}: {result.message}"
                    )

    # Finish the speech session.
    for speech_event in pipeline.finish():
        print(f"[EVENT] {speech_event.event_type.value}")

        results = bridge.process_speech_event(speech_event)
        transcript_events.extend(results)

    final_transcript = orchestrator.get_transcript()

    print("\n" + "=" * 60)
    print("FINAL TRANSCRIPT")
    print("=" * 60)
    print(final_transcript)

    print("\n" + "=" * 60)
    print("DEMO SUMMARY")
    print("=" * 60)
    print(f"Audio chunks forwarded: {len(bridge.get_received_sequence_ids(session_id))}")
    print(f"Transcript events: {sum(e.event_type == 'transcript' for e in transcript_events)}")
    print(f"Total speech events: {len(pipeline.events)}")
    print("Shared W2 transcription integration completed successfully.")


if __name__ == "__main__":
    main()
