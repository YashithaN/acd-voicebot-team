"""All remote calls are intercepted. Set WHISPER_TEST_WAV to run real local inference."""
import json
import os
from types import SimpleNamespace
from unittest.mock import Mock
import wave

from fastapi.testclient import TestClient
import httpx
from groq import Groq
import pytest

from backend import app as api
from backend import assistant
from backend.reminders import ReminderStore
from context_reasoning.groq_client import GroqClient
from speech_to_text.local import WhisperClient, ProviderAdapter


def simulated_groq(request):
    content = json.loads(request.content)
    question = json.loads(content["messages"][-1]["content"])["question"]
    assert "reminder" in question.lower()
    data = dict(answer="Please check the reminder.", confidence=0.9, proposal=dict(
        kind="reminder", operation="create", title="Study", due_at="2099-01-01T09:00:00+05:30"))
    return httpx.Response(200, json={"id": "sim", "created": 1, "model": "test",
        "object": "chat.completion", "choices": [{"index": 0, "finish_reason": "stop",
        "message": {"role": "assistant", "content": json.dumps(data)}}]})


def simulated_client():
    return GroqClient(Groq(api_key="test-only", max_retries=0,
                          http_client=httpx.Client(transport=httpx.MockTransport(simulated_groq))))


@pytest.mark.parametrize("mode", ["approved", "rejected", "real_local"])
def test_hybrid(tmp_path, monkeypatch, mode):
    if mode == "real_local":
        if not os.getenv("WHISPER_TEST_WAV"):
            pytest.skip("Optional real Whisper integration")
        with wave.open(os.environ["WHISPER_TEST_WAV"]) as wav:
            data = wav.readframes(wav.getnframes())
    else:
        data = b"\x10\x13" * 16000
        factory = Mock()
        factory.return_value.transcribe.return_value = (
            [SimpleNamespace(text="set a reminder", avg_logprob=-.1)], SimpleNamespace(language="en"))
        monkeypatch.setattr("backend.recognition.local_provider", lambda: ProviderAdapter(WhisperClient(factory)))
    store = ReminderStore(tmp_path / "test.sqlite3")
    monkeypatch.setattr(api, "ReminderStore", lambda: store)
    monkeypatch.setattr(assistant, "ReminderStore", lambda: store)
    monkeypatch.setattr(assistant, "GroqClient", simulated_client)
    with TestClient(api.app) as client:
        sid = client.post("/sessions", json={"deviceName": "Browser default microphone",
                          "permissionState": "granted", "captureMode": "hybrid"}).json()["sessionId"]
        with client.websocket_connect(f"/sessions/{sid}/audio", subprotocols=[api.PCM_PROTOCOL],
                                      headers={"origin": api.ORIGINS[0]}) as ws:
            ws.receive_json()
            for offset in range(0, len(data), 640):
                ws.send_bytes(data[offset:offset+640].ljust(640, b"\0"))
            ws.send_text("stop")
            assert ws.receive_json()["type"] == "transcript_event"
            assert ws.receive_json()["type"] == "assistant_reply"
            proposal = ws.receive_json()["approval"]
            assert ws.receive_json()["audioState"] == "stopped"
        assert not store.list_items("reminder")
        url = f"/sessions/{sid}/approvals/{proposal['approvalId']}"
        assert client.post(url, json={"decision": "yes"}).status_code == 400
        decision = "rejected" if mode == "rejected" else "approved"
        result = client.post(url, json={"decision": decision}).json()
        assert result["executed"] == (decision == "approved")
        assert len(store.list_items("reminder")) == int(result["executed"])
        assert client.post(url, json={"decision": "approved"}).status_code == 409
        api.sessions.pop(sid)
