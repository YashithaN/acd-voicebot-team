"""Exercise typed and voice action routing without live provider traffic."""
from datetime import datetime, timedelta, timezone
import json
import os
from types import SimpleNamespace
from unittest.mock import Mock
import wave

from fastapi.testclient import TestClient
import pytest

from backend import app as api, assistant
from backend.reminders import ReminderStore
from context_reasoning.groq_client import GroqClient
from context_reasoning.grounding import FactResolver, UNVERIFIED
from context_reasoning.reminder_intent import local_now
from speech_to_text.adapter import ProviderAdapter
from speech_to_text.local import WhisperClient

QUESTION = "Create a reminder called AI project review for tomorrow at 10 AM."


@pytest.fixture
def no_lookup(monkeypatch):
    lookup = Mock(side_effect=AssertionError("Actions must bypass retrieval"))
    monkeypatch.setattr(FactResolver, "lookup", lookup)
    yield
    lookup.assert_not_called()


@pytest.mark.parametrize("text,title,expected", [
    (QUESTION, "AI project review", "10:00"),
    ("Creminder called AI project review for tomorrow at 10am.", "AI project review", "10:00"),
    ("A reminder named Lab review for tomorrow at 3 pm.", "Lab review", "15:00"),
    ("Please set a reminder named Read chapter 3 tomorrow at 7:45 p.m.", "Read chapter 3", "19:45"),
    ("Remind me to check the World Cup final tomorrow at 12 PM",
     "check the World Cup final", "12:00"),
    ("Add a reminder titled Midnight review for tomorrow at 12 am", "Midnight review", "00:00"),
    ("Create a reminder called Team call, tomorrow at ten a.m.", "Team call", "10:00"),
])
def test_typed_actions_skip_model_and_retrieval(monkeypatch, no_lookup, text, title, expected):
    # Already Dec 31 in India. The next local day crosses the year boundary.
    fixed = datetime(2026, 12, 30, 19, tzinfo=timezone.utc)
    monkeypatch.setattr("context_reasoning.groq_client.local_now", lambda: fixed)
    sdk = Mock()
    result = GroqClient(sdk).answer(text)
    assert result.intent == "ACTION_REQUEST" and result.mode == "local"
    assert not result.sources and UNVERIFIED not in result.answer
    p = result.proposal
    assert (p.operation, p.kind, p.title) == ("create", "reminder", title)
    assert p.due_at.isoformat() == f"2027-01-01T{expected}:00+05:30"
    sdk.chat.completions.create.assert_not_called()


@pytest.mark.parametrize("details", ["tomorrow at 10", "tomorrow at 13 PM",
    "tomorrow at 9:65 AM", "tomorrow", "tomorrow at 9 AM or 10 AM",
    "2027-02-30 at 7 PM", "today or tomorrow at 9 AM"])
def test_ambiguous_commands_ask_instead_of_guessing(no_lookup, details):
    result = GroqClient().answer("Create a reminder named Review for " + details)
    assert result.intent == "ACTION_REQUEST" and result.proposal is None
    assert "?" in result.answer and UNVERIFIED not in result.answer


@pytest.mark.parametrize("raw", [
    json.dumps(dict(answer="Cannot verify.", requires_verification=True, confidence=.9)),
    json.dumps(dict(answer="Please confirm 2026-12-15.", confidence=.7)),
    json.dumps(dict(answer="Done", confidence=.7, proposal={"operation": "create"})),
    "invalid JSON",
])
def test_provider_fallback_cannot_become_factual(no_lookup, raw):
    sdk = Mock()
    sdk.chat.completions.create.return_value.choices = [
        SimpleNamespace(finish_reason="stop", message=SimpleNamespace(content=raw))]
    result = GroqClient(sdk).answer("Create a reminder for next Monday")
    assert result.intent == "ACTION_REQUEST" and result.proposal is None
    assert result.mode != "retrieval" and "?" in result.answer
    sdk.chat.completions.create.assert_called_once()


def test_unclear_fragment_and_non_create_intents(no_lookup):
    client = GroqClient()
    assert client.answer("Minder called Lab").proposal is None
    from context_reasoning.reminder_intent import parse_reminder
    for lead in ("Delete a", "Update the", "Do not create a", "Who created a"):
        assert parse_reminder(lead + " reminder called Lab tomorrow at 4 pm", local_now()) is None


def test_factual_topic_does_not_override_command():
    client = GroqClient()
    assert "runners-up" in client.answer("What about 2023, the player world cup though?").answer
    assert client.answer(QUESTION).proposal.title == "AI project review"
    assert client.answer("Who won the 2011 World Cup?").mode == "retrieval"


@pytest.mark.parametrize("case", ["approved", "rejected", "expired", "whisper"])
def test_voice_through_approval_api(tmp_path, monkeypatch, no_lookup, case):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    if case == "whisper":
        if not os.getenv("NAMED_REMINDER_WAV"):
            pytest.skip("Set NAMED_REMINDER_WAV to the synthesized named reminder")
        with wave.open(os.environ["NAMED_REMINDER_WAV"]) as wav:
            assert wav.getparams()[:3] == (1, 2, 16000)
            data = wav.readframes(wav.getnframes())
    else:
        data = bytes([16, 19]) * 16000
        factory = Mock()
        factory.return_value.transcribe.return_value = (
            [SimpleNamespace(text=QUESTION, avg_logprob=-.1)], SimpleNamespace(language="en"))
        monkeypatch.setattr("backend.recognition.local_provider", lambda: ProviderAdapter(WhisperClient(factory)))
    store = ReminderStore(tmp_path / "voice.sqlite3")
    monkeypatch.setattr(api, "ReminderStore", lambda: store)
    monkeypatch.setattr(assistant, "ReminderStore", lambda: store)
    expected = (local_now().date() + timedelta(days=1)).isoformat() + "T10:00:00+05:30"
    with TestClient(api.app) as client:
        sid = client.post("/sessions", json={"deviceName": "Browser default microphone",
                          "permissionState": "granted", "captureMode": "hybrid"}).json()["sessionId"]
        with client.websocket_connect(f"/sessions/{sid}/audio", subprotocols=[api.PCM_PROTOCOL],
                                      headers={"origin": api.ORIGINS[0]}) as ws:
            ws.receive_json()
            for offset in range(0, len(data), 640):
                ws.send_bytes(data[offset:offset+640].ljust(640, bytes(1)))
            ws.send_text("stop")
            assert "AI project review" in ws.receive_json()["event"]["segment"]["text"]
            assert UNVERIFIED not in ws.receive_json()["text"]
            pending = ws.receive_json()["approval"]
            assert "AI project review" in pending["summary"] and expected in pending["summary"]
            assert ws.receive_json()["audioState"] == "stopped"
        assert not store.list_items("reminder")
        key = pending["approvalId"]
        if case == "expired":
            monkeypatch.setattr("backend.reminders.clock", lambda: pending["expiresAtMs"])
        decision = "rejected" if case == "rejected" else "approved"
        url = f"/sessions/{sid}/approvals/{key}"
        result = client.post(url, json={"decision": decision}).json()
        executed = case in ("approved", "whisper")
        assert result["executed"] == executed
        assert result["status"] == {"expired": "timed_out", "rejected": "rejected"}.get(case, "executed")
        assert client.post(url, json={"decision": "approved"}).status_code == 409
        items = ReminderStore(store.path).list_items("reminder")
        assert len(items) == int(executed)
        if executed:
            assert items[0]["title"] == "AI project review" and items[0]["due_at"] == expected
            assert "created" in result["message"]
        assert store.audit(key)[-1]["event"] == result["status"]
        api.sessions.pop(sid)
