from audio.buffer import BoundedAudioBuffer
from audio.events import SpeechEventType
from audio.pipeline import AudioEventPipeline
from audio.schemas import AudioChunk, AudioFormat
from audio.vad import MockVAD


def make_stress_chunk(sequence_id, audio_format):
    return AudioChunk(
        data=b"\x00\x00" * 160,
        timestamp=sequence_id * 0.01,
        sequence_id=sequence_id,
        audio_format=audio_format,
    )


def test_buffer_stays_within_capacity_under_10000_chunks():
    audio_format = AudioFormat(
        sample_rate=16000,
        channels=1,
        sample_width=2,
    )
    buffer = BoundedAudioBuffer(capacity=100)

    for sequence_id in range(10000):
        buffer.add(make_stress_chunk(sequence_id, audio_format))
        assert len(buffer) <= 100

    assert len(buffer) == 100
    assert buffer.dropped_chunks == 9900
    assert buffer.is_full


def test_buffer_preserves_fifo_order_under_load():
    audio_format = AudioFormat(
        sample_rate=16000,
        channels=1,
        sample_width=2,
    )
    buffer = BoundedAudioBuffer(capacity=1000)

    for sequence_id in range(1000):
        assert buffer.add(
            make_stress_chunk(sequence_id, audio_format)
        )

    for expected_id in range(1000):
        chunk = buffer.get()
        assert chunk.sequence_id == expected_id

    assert buffer.is_empty


def test_buffer_tracks_dropped_chunks_under_stress():
    audio_format = AudioFormat(
        sample_rate=16000,
        channels=1,
        sample_width=2,
    )
    buffer = BoundedAudioBuffer(capacity=50)

    for sequence_id in range(500):
        buffer.add(make_stress_chunk(sequence_id, audio_format))

    assert len(buffer) == 50
    assert buffer.dropped_chunks == 450
    assert buffer.last_sequence_id == 499


def test_pipeline_handles_10000_chunks_with_bounded_event_history():
    audio_format = AudioFormat(
        sample_rate=16000,
        channels=1,
        sample_width=2,
    )

    pipeline = AudioEventPipeline(
        vad=MockVAD(
            threshold=0.5,
            min_speech_duration_ms=100,
        ),
        session_id="long-session",
        correlation_id="stress-test",
    )

    # Process 10,000 sequential audio chunks.
    for sequence_id in range(10000):
        pipeline.process_chunk(
            chunk=make_stress_chunk(sequence_id, audio_format),
            audio_level=0.8,
            duration_ms=100,
        )

    # Finish the session.
    pipeline.finish()

    # Verify that all chunks were processed in sequence.
    assert pipeline.last_sequence_id == 9999

    # Verify that event history never exceeds its configured limit.
    assert len(pipeline.events) <= pipeline.MAX_RETAINED_EVENTS
    assert len(pipeline.events) == pipeline.MAX_RETAINED_EVENTS

    # Verify that the latest audio event is retained.
    last_audio_event = next(
        event
        for event in reversed(pipeline.events)
        if event.event_type == SpeechEventType.AUDIO_CHUNK
    )

    assert last_audio_event.sequence_id == 9999

    # Verify that the session was properly closed.
    assert pipeline.speech_active is False

    assert pipeline.events[-1].event_type == SpeechEventType.SPEECH_ENDED