from audio.pipeline import AudioEventPipeline
from audio.mock_source import MockAudioSource
from audio.schemas import AudioFormat
from audio.vad import MockVAD

from speech_to_text.audio_bridge import AudioToSpeechBridge
from speech_to_text.orchestrator import SpeechToTextOrchestrator
from speech_to_text.fake_transcriber import FakeTranscriber


def test_audio_pipeline_reaches_mock_transcriber_end_to_end():
    session_id = "e2e-session-001"
    correlation_id = "e2e-correlation-001"

    audio_format = AudioFormat(
        sample_rate=16000,
        channels=1,
        sample_width=2
    )

    source = MockAudioSource(
        audio_data=bytes(range(256)),
        audio_format=audio_format,
        chunk_size=320
    )

    pipeline = AudioEventPipeline(
        vad=MockVAD(
            threshold=0.5,
            min_speech_duration_ms=100
        ),
        session_id=session_id,
        correlation_id=correlation_id
    )

    orchestrator = SpeechToTextOrchestrator(
        provider=FakeTranscriber()
    )

    bridge = AudioToSpeechBridge(
        orchestrator=orchestrator,
        session_id=session_id
    )

    transcript_events = []
    speech_events_seen = []

    for chunk in source.stream():
        speech_events = pipeline.process_chunk(
            chunk=chunk,
            audio_level=0.8,
            duration_ms=100
        )

        for speech_event in speech_events:
            assert speech_event.session_id == session_id
            assert speech_event.correlation_id == correlation_id

            speech_events_seen.append(speech_event)

            result = bridge.process_speech_event(speech_event)
            transcript_events.extend(result)

    for speech_event in pipeline.finish():
        assert speech_event.session_id == session_id
        assert speech_event.correlation_id == correlation_id

        speech_events_seen.append(speech_event)

        result = bridge.process_speech_event(speech_event)
        transcript_events.extend(result)

    assert speech_events_seen
    assert transcript_events

    # Use the shared W2 API: no session ID argument.
    transcript = orchestrator.get_transcript()

    assert isinstance(transcript, str)
    assert transcript.strip()

    # Validate the shared W2 transcript event contract.
    assert any(
        event.event_type == "transcript"
        and event.segment is not None
        and event.segment.text.strip()
        for event in transcript_events
    )

    # Verify that the Week 3 bridge forwarded the audio chunk.
    assert bridge.get_received_sequence_ids(session_id) == [0]
