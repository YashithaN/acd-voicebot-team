from threading import Event
from unittest.mock import Mock

import pytest

from audio.schemas import AudioChunk, AudioFormat
from speech_to_text.adapter import ProviderAdapter
from speech_to_text.audio_bridge import AudioToSpeechBridge
from speech_to_text.error_handler import SpeechToTextError, TranscriptionCancelled
from speech_to_text.orchestrator import SpeechToTextOrchestrator
from speech_to_text.schemas import TranscriptEvent, TranscriptSegment


PCM = AudioChunk(bytes(640), 0.04, 2, AudioFormat(16000, 1))


def bridge(client):
    return AudioToSpeechBridge(SpeechToTextOrchestrator(ProviderAdapter(client)), "session")


def test_injected_provider_receives_format_and_metadata():
    client = Mock()
    segment = TranscriptSegment("segment", "audio-session-2", 2, 40, 60, "fixture", 1, True)
    client.recognize.return_value = [TranscriptEvent("event", "transcript", 60, segment)]
    events = bridge(client).process_chunk(PCM, correlation_id="trace")
    request, cancel = client.recognize.call_args.args
    assert request.audio == PCM and isinstance(cancel, Event)
    assert request.chunk_id == "audio-session-2"
    assert request.session_id == "session" and request.correlation_id == "trace"
    assert events[0].segment.session_id == "session"
    assert "audio=" not in repr(request)


@pytest.mark.parametrize("key,value", [
    ("audio_format", AudioFormat(44100, 2)), ("audio_data", b"x"),
    ("session_id", ""), ("start_ms", -1),
])
def test_invalid_input_never_reaches_client(key, value):
    client = Mock()
    data = bridge(client).convert_chunk(PCM)
    data[key] = value
    with pytest.raises(ValueError):
        ProviderAdapter(client).transcribe(data)
    client.recognize.assert_not_called()


def test_provider_cancellation_and_invalid_output():
    client = Mock()
    data = bridge(client).convert_chunk(PCM)
    cancel = Event()
    cancel.set()
    with pytest.raises(TranscriptionCancelled):
        ProviderAdapter(client).transcribe(data, cancel)
    client.recognize.assert_not_called()
    client.recognize.return_value = ["invalid"]
    with pytest.raises(TypeError):
        ProviderAdapter(client).transcribe(data)


def test_provider_error_does_not_fabricate_transcript():
    client = Mock()
    client.recognize.side_effect = SpeechToTextError("offline", "NETWORK_ERROR", False)
    pipeline = bridge(client)
    event, = pipeline.process_chunk(PCM)
    assert event.error_code == "NETWORK_ERROR" and event.segment is None
    assert not pipeline.orchestrator.fallback_used
