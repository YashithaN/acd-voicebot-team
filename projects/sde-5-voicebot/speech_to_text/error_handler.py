import time
import inspect
import threading

from concurrent.futures import (
    ThreadPoolExecutor,
    TimeoutError as FuturesTimeoutError
)


class SpeechToTextError(Exception):

    def __init__(self, message, error_code, retryable):
        super().__init__(message)
        self.error_code = error_code
        self.retryable = retryable


def normalize_error(error):

    if isinstance(error, FuturesTimeoutError):
        return SpeechToTextError(
            "Speech recognition timed out",
            "TIMEOUT",
            True
        )

    if isinstance(error, ValueError):
        return SpeechToTextError(
            "The audio input is invalid",
            "INVALID_INPUT",
            False
        )

    return SpeechToTextError(
        "Speech recognition provider failed",
        "PROVIDER_ERROR",
        True
    )


def transcribe_with_retry(
    provider,
    audio_chunk,
    timeout_seconds=5,
    max_retries=2,
    cancellation_event=None
):

    if timeout_seconds <= 0 or max_retries < 0:
        raise ValueError("Invalid timeout or retry configuration")

    cancellation_event = cancellation_event or threading.Event()

    provider_method = provider.transcribe
    parameters = inspect.signature(provider_method).parameters

    supports_cancellation = (
        "cancellation_event" in parameters
        or any(
            parameter.kind == inspect.Parameter.VAR_KEYWORD
            for parameter in parameters.values()
        )
    )

    for attempt in range(max_retries + 1):

        if cancellation_event.is_set():
            raise SpeechToTextError(
                "Transcription cancelled",
                "CANCELLED",
                False
            )

        executor = ThreadPoolExecutor(max_workers=1)

        try:
            if supports_cancellation:
                future = executor.submit(
                    provider_method,
                    audio_chunk,
                    cancellation_event=cancellation_event
                )
            else:
                future = executor.submit(
                    provider_method,
                    audio_chunk
                )

            result = future.result(timeout=timeout_seconds)

            if cancellation_event.is_set():
                raise SpeechToTextError(
                    "Transcription cancelled",
                    "CANCELLED",
                    False
                )

            executor.shutdown(wait=False)
            return result

        except SpeechToTextError:
            future.cancel()
            executor.shutdown(wait=False, cancel_futures=True)
            raise

        except Exception as error:

            future.cancel()
            executor.shutdown(wait=False, cancel_futures=True)

            if cancellation_event.is_set():
                raise SpeechToTextError(
                    "Transcription cancelled",
                    "CANCELLED",
                    False
                ) from error

            normalized = normalize_error(error)

            if not normalized.retryable:
                raise normalized from error

            if attempt == max_retries:
                raise normalized from error

            time.sleep(0.1 * (attempt + 1))