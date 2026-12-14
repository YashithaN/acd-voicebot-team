import os
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock
import wave

import pytest

from audio.schemas import AudioChunk
from speech_to_text.adapter import ProviderAdapter
from speech_to_text.error_handler import SpeechToTextError, TranscriptionCancelled
from speech_to_text.local import FORMAT, SpeechBuffer, WhisperClient, wav_stream

LOUD = (1000).to_bytes(2, "little") * 320


def frame(i, loud=True):
    return AudioChunk(LOUD if loud else bytes(640), i / 50, i, FORMAT)


def payload(chunk):
    return dict(audio_data=chunk.data, audio_format=FORMAT, chunk_id="test",
                start_ms=round(chunk.timestamp * 1000), sequence_number=chunk.sequence_id,
                session_id="session", correlation_id="trace")


def test_speech_boundaries_and_wav():
    buf = SpeechBuffer()
    for i in range(60):
        assert buf.feed(frame(i, 20 <= i < 31)) is None
    chunk = buf.feed(frame(60, False))
    assert chunk.timestamp == .2
    with wave.open(wav_stream(chunk)) as wav:
        assert wav.getparams()[:4] == (1, 2, 16000, 51 * 320)
        assert wav.readframes(51 * 320) == chunk.data
    assert buf.flush() is None
    for i in range(8):
        buf.feed(frame(i))
    assert buf.flush().sequence_id == 1


def test_silence_spikes_and_limit():
    buf = SpeechBuffer()
    for i in range(100):
        assert buf.feed(frame(i, i == 2)) is None
    assert buf.flush() is None
    for i in range(1249):
        assert buf.feed(frame(i)) is None
    assert len(buf.feed(frame(1249)).data) == 1250 * 640


def test_model_settings_empty_output_and_cancellation(monkeypatch):
    for k, v in (("MODEL", "tiny"), ("DEVICE", "cpu"), ("COMPUTE_TYPE", "int8")):
        monkeypatch.setenv("WHISPER_" + k, v)
    factory = Mock()
    model = factory.return_value
    model.transcribe.return_value = ([], None)
    adapter = ProviderAdapter(WhisperClient(factory))
    data = payload(frame(0))
    with pytest.raises(ValueError):
        adapter.transcribe({**data, "audio_data": b""})
    assert adapter.transcribe(data) == []
    assert factory.call_args.args == ("tiny",)
    assert factory.call_args.kwargs["compute_type"] == "int8"
    assert factory.call_args.kwargs["device"] == "cpu"
    model.transcribe.return_value = ([SimpleNamespace(text=" hello ", avg_logprob=-.2)],
                                     SimpleNamespace(language="en"))
    event, = adapter.transcribe(data)
    assert event.segment.text == "hello" and event.segment.is_final
    assert factory.call_count == 1
    cancel = Event()
    cancel.set()
    with pytest.raises(TranscriptionCancelled):
        adapter.transcribe(data, cancel)
    model.transcribe.side_effect = RuntimeError("sensitive")
    with pytest.raises(SpeechToTextError) as exc:
        adapter.transcribe(data)
    assert "sensitive" not in str(exc.value)


@pytest.mark.skipif(not os.getenv("WHISPER_TEST_WAV"), reason="Optional real model test")
def test_real_whisper_study_reminder():
    with wave.open(os.environ["WHISPER_TEST_WAV"]) as wav:
        assert wav.getparams()[:3] == (1, 2, 16000)
        chunk = AudioChunk(wav.readframes(wav.getnframes()), 0, 0, FORMAT)
    event, = ProviderAdapter(WhisperClient()).transcribe(payload(chunk))
    assert "reminder" in event.segment.text.lower()


def test_hybrid_socket_transcribes_one_complete_phrase(monkeypatch):
    from fastapi.testclient import TestClient
    from backend.app import app, sessions, ORIGINS, PCM_PROTOCOL

    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    factory = Mock()
    factory.return_value.transcribe.return_value = (
        [SimpleNamespace(text="test phrase", avg_logprob=-.1)], SimpleNamespace(language="en"))
    monkeypatch.setattr("backend.recognition.local_provider", lambda: ProviderAdapter(WhisperClient(factory)))
    with TestClient(app) as client:
        sid = client.post("/sessions", json=dict(captureMode="hybrid", permissionState="granted",
                          deviceName="Browser default microphone")).json()["sessionId"]
        with client.websocket_connect(f"/sessions/{sid}/audio", headers={"origin": ORIGINS[0]},
                                      subprotocols=[PCM_PROTOCOL]) as ws:
            ws.receive_json()
            for _ in range(20):
                ws.send_bytes(LOUD)
            ws.send_text("stop")
            result = ws.receive_json()
            assert result["event"]["segment"]["text"] == "test phrase"
            assert result["event"]["segment"]["end_ms"] == 400
            assert "not configured" in ws.receive_json()["text"]
            assert ws.receive_json()["audioState"] == "stopped"
        assert factory.return_value.transcribe.call_count == 1
        sessions.pop(sid)
