import logging

from speech_to_text.schemas import TranscriptEvent


def log_transcription_event(
    logger: logging.Logger,
    event: TranscriptEvent,
) -> None:
    """
    Log safe transcription metadata only.

    Never logs transcript text, audio data,
    raw provider exceptions or audio payloads.
    """

    logger.info(
        "Speech-to-text event processed",
        extra={
            "event_type": event.event_type,
            "error_code": event.error_code,
            "retryable": event.retryable,
        },
    )
