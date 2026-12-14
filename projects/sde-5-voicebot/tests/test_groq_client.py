import json
import httpx
import pytest
from groq import Groq

from context_reasoning.groq_client import GroqClient, Proposal
from context_reasoning.llm_adapter import LLMAdapterError
from context_reasoning.synthetic_frames import create_sample_context


def sdk(handler):
    return Groq(api_key="test-only", max_retries=0,
                http_client=httpx.Client(transport=httpx.MockTransport(handler)))


def response(content):
    return httpx.Response(200, json={"id": "test", "created": 1, "model": "test",
        "object": "chat.completion", "choices": [{"index": 0, "finish_reason": "stop",
        "message": {"role": "assistant", "content": content}}]})


def test_history_and_structured_proposal(monkeypatch):
    calls = []
    monkeypatch.setenv("GROQ_MODEL", "test-model")

    def handler(request):
        calls.append(json.loads(request.content))
        return response(json.dumps(dict(answer="Review the reminder.", confidence=.9,
            grounded_item_ids=["item-003"], proposal=dict(operation="create", kind="reminder",
            title="Study", due_at="2035-03-10T10:30:00+05:30"))))

    client = GroqClient(sdk(handler))
    result = client.answer("set a reminder", create_sample_context())
    assert result.mode == "groq" and result.proposal.title == "Study"
    client.answer("follow up", create_sample_context())
    assert calls[0]["model"] == "test-model"
    assert calls[1]["messages"][1]["content"] == "set a reminder"
    assert len(calls[1]["messages"]) == 4
    client.close()
    assert not client.history


@pytest.mark.parametrize("error", ["timeout", "limit", "invalid", "unknown", "unsafe"])
def test_safe_failures(error, caplog):
    def handler(request):
        if error == "timeout":
            raise httpx.ReadTimeout("secret", request=request)
        if error == "limit":
            return httpx.Response(429, json={"message": "secret"})
        if error == "invalid":
            return response("secret")
        return response(json.dumps(dict(answer="secret", confidence=.9,
            grounded_item_ids=["unknown"] if error == "unknown" else [],
            proposal={"operation": "shell"} if error == "unsafe" else None)))

    client = GroqClient(sdk(handler))
    with pytest.raises(LLMAdapterError) as failure:
        client.answer("secret")
    assert "secret" not in str(failure.value) + caplog.text
    assert not client.history


def test_missing_key(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    with pytest.raises(LLMAdapterError, match="not configured"):
        GroqClient().answer("test")


@pytest.mark.parametrize("bad", [None, "2032-02-30T09:00:00Z", "2032-02-01T09:00", 123])
def test_bad_dates(bad):
    with pytest.raises(ValueError):
        Proposal(operation="create", kind="reminder", title="Study", due_at=bad)
