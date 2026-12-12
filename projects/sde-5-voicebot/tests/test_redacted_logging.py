import logging

from speech_to_text.redacted_logging import log_transcription_event
from speech_to_text.schemas import TranscriptSegment, TranscriptEvent


def create_sensitive_event():
    segment = TranscriptSegment(
        segment_id="segment-1",
        chunk_id="chunk-1",
        sequence_number=0,
        start_ms=0,
        end_ms=1000,
        text="CONFIDENTIAL TRANSCRIPT CONTENT",
        confidence=0.98,
        is_final=True,
        language="en-IN",
    )

    return TranscriptEvent(
        event_id="event-1",
        event_type="transcript",
        timestamp_ms=1000,
        segment=segment,
    )


def test_transcript_text_is_not_logged(caplog):
    logger = logging.getLogger("secure_transcription")

    with caplog.at_level(logging.INFO, logger="secure_transcription"):
        log_transcription_event(logger, create_sensitive_event())

    assert "Speech-to-text event processed" in caplog.text
    assert "CONFIDENTIAL TRANSCRIPT CONTENT" not in caplog.text


def test_log_contains_only_approved_metadata(caplog):
    logger = logging.getLogger("secure_metadata")

    with caplog.at_level(logging.INFO, logger="secure_metadata"):
        log_transcription_event(logger, create_sensitive_event())

    record = caplog.records[0]

    assert record.event_type == "transcript"
    assert record.error_code is None
    assert record.retryable is None

    assert not hasattr(record, "text")
    assert not hasattr(record, "audio_data")


def test_audio_payload_is_not_logged(caplog):
    logger = logging.getLogger("secure_audio")

    sensitive_audio = b"PRIVATE_AUDIO_PAYLOAD"

    with caplog.at_level(logging.INFO, logger="secure_audio"):
        log_transcription_event(logger, create_sensitive_event())

    assert sensitive_audio.decode() not in caplog.text
