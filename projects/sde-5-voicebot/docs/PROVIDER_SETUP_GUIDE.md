# Speech-to-Text Provider Setup Guide

## 1. Overview

The Speech-to-Text module provides a common interface for integrating speech recognition providers.

It currently uses FakeTranscriber for deterministic testing without external APIs or API keys.

## 2. Provider Architecture

The module uses the SpeechToTextAdapter interface.

Every provider must implement:

    transcribe(audio_chunk) -> List[TranscriptEvent]

The provider receives an audio chunk and returns transcript events.

Each transcript event contains:
- Event ID
- Event type
- Timestamp
- Transcript segment or error information

Session isolation is managed separately by the orchestrator.

## 3. Mock Provider Setup

FakeTranscriber is used for testing.

Features:
- Deterministic transcript generation.
- No API key required.
- No internet connection required.
- Supports predictable mock transcription.

Example:

    from speech_to_text.fake_transcriber import FakeTranscriber

    provider = FakeTranscriber()

The orchestrator receives the provider through dependency injection.

Automatic provider fallback is not currently implemented.

## 4. Integrating a Real Provider

A real speech recognition provider must implement SpeechToTextAdapter.

Basic structure:

    from speech_to_text.adapter import SpeechToTextAdapter

    class RealProvider(SpeechToTextAdapter):

        def transcribe(self, audio_chunk):
            # Send audio to the selected provider.
            # Convert the response into TranscriptEvent objects.
            pass

The implementation must:
- Validate incoming audio.
- Handle provider errors.
- Return valid TranscriptEvent objects.
- Preserve session and sequence information.
- Support cancellation where possible.

A real speech recognition provider has not yet been integrated.

## 5. API Key and Configuration Security

For future external provider integrations:

- Store API keys in environment variables.
- Never hardcode API keys.
- Never commit credentials to GitHub.
- Avoid logging sensitive provider responses.
- Never expose audio payloads or transcript text in logs.

Example:

    SPEECH_API_KEY=your_api_key

This configuration is for future provider integration and is not currently required.

## 6. Error Handling and Retry

The module supports normalized error handling and bounded retries.

Supported error categories:

| Error | Description | Retryable |
|---|---|---|
| TIMEOUT | Provider request timed out | Yes |
| INVALID_INPUT | Invalid audio input | No |
| PROVIDER_ERROR | General provider failure | Yes |
| CANCELLED | Transcription cancelled | No |
| INTERNAL_ERROR | Unexpected orchestrator error | No |

Retry behaviour:
- Default maximum retries: 2.
- Maximum total attempts: 3.
- Retry delays increase between attempts.
- Non-retryable errors are returned immediately.

Automatic fallback to another provider is not currently implemented.

## 7. Cancellation Support

The orchestrator supports transcription cancellation.

Features:
- Cancellation using session ID and chunk ID.
- Cooperative cancellation for compatible providers.
- Prevention of late transcript acceptance.
- Independent cancellation across sessions.

Providers can accept a cancellation_event parameter to support cooperative cancellation.

For providers that do not support cancellation, an already-running operation may continue in the background. However, the orchestrator prevents its late result from being accepted after cancellation.

## 8. Redacted Logging

The redacted logging utility records only approved metadata.

Logged information:
- Event type.
- Error code.
- Retryable status.

The following information must never be logged:
- Transcript text.
- Audio payloads.
- Raw provider exceptions.
- Sensitive credentials.

## 9. Latency Benchmark

The project includes a reproducible latency benchmark.

Run:

    python -m benchmarks.latency_benchmark --iterations 30 --warmups 5

The benchmark records:
- Minimum latency.
- Maximum latency.
- Average latency.
- Median latency.
- P95 latency.

Results are saved in:

    benchmarks/results/latency_benchmark.json

Important: These measurements represent FakeTranscriber mock-processing latency, not real speech recognition latency.

## 10. Known Limitations

- Real speech recognition integration is not implemented.
- FakeTranscriber generates predefined mock text.
- No actual speech recognition accuracy is measured.
- Real provider latency may differ significantly.
- Cancellation depends on provider cooperation.
- Automatic provider fallback is not implemented.
- External API configuration is not currently required.

## 11. Running Regression Tests

Run all project tests:

    python -m pytest -q

The tests cover:
- Transcript validation.
- Duplicate event prevention.
- Long-session consistency.
- Out-of-order events.
- Cancellation handling.
- Redacted logging.
- Latency benchmarking.
- Regression fixtures.

## 12. Conclusion

The module provides a structured and testable foundation for speech-to-text integration.

It supports mock transcription, transcript lifecycle management, cancellation, latency benchmarking, bounded retries, error handling and secure logging.