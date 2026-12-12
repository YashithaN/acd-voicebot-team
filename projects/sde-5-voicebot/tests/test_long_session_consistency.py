from speech_to_text.accumulator import TranscriptAccumulator
from speech_to_text.schemas import TranscriptSegment, TranscriptEvent


def create_long_session_event(sequence):
    chunk_id = f"chunk-{sequence}"

    segment = TranscriptSegment(
        segment_id=f"segment-{sequence}",
        chunk_id=chunk_id,
        sequence_number=sequence,
        start_ms=sequence * 1000,
        end_ms=(sequence + 1) * 1000,
        text=f"Transcript {sequence}",
        confidence=0.95,
        is_final=True,
        language="en-IN",
    )

    return TranscriptEvent(
        event_id=f"event-{sequence}",
        event_type="transcript",
        timestamp_ms=(sequence + 1) * 1000,
        segment=segment,
    )


def test_long_session_preserves_all_1000_segments():
    accumulator = TranscriptAccumulator()

    for sequence in range(1000):
        accumulator.add_event(create_long_session_event(sequence))

    segments = accumulator.get_segments()

    assert len(segments) == 1000
    assert [s.sequence_number for s in segments] == list(range(1000))


def test_long_session_handles_out_of_order_events():
    accumulator = TranscriptAccumulator()

    for sequence in reversed(range(100)):
        accumulator.add_event(create_long_session_event(sequence))

    segments = accumulator.get_segments()

    assert len(segments) == 100
    assert [s.sequence_number for s in segments] == list(range(100))


def test_long_session_rejects_duplicate_events():
    accumulator = TranscriptAccumulator()
    event = create_long_session_event(1)

    assert accumulator.add_event(event) is True
    assert accumulator.add_event(event) is False

    assert len(accumulator.get_segments()) == 1


def test_long_session_does_not_create_duplicate_segments():
    accumulator = TranscriptAccumulator()

    for _ in range(5):
        for sequence in range(100):
            accumulator.add_event(create_long_session_event(sequence))

    segments = accumulator.get_segments()

    assert len(segments) == 100
    assert len({s.chunk_id for s in segments}) == 100


def test_long_session_preserves_sequence_gaps():
    accumulator = TranscriptAccumulator()

    for sequence in [0, 2, 5, 8]:
        accumulator.add_event(create_long_session_event(sequence))

    segments = accumulator.get_segments()

    assert [s.sequence_number for s in segments] == [0, 2, 5, 8]
    assert len(segments) == 4
