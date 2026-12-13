"""Tests for the provider-free LLM client adapter."""

import json
import logging

import pytest

from context_reasoning.llm_adapter import (
    LLMAdapter,
    LLMAdapterError,
)
from context_reasoning.reasoning_rules import expected_mock_answer
from context_reasoning.schemas import ReasoningRequest
from context_reasoning.synthetic_frames import create_sample_context


SENSITIVE_VALUES = [
    "person@example.org",
    "Bearer bearer-secret-value",
    "eyJhbGciOi.testpayload.signature",
    "sk-test_12345678901234567890",
    "+1 (415) 555-2671",
]


def make_request():
    return ReasoningRequest(
        request_id="llm-test-001",
        question="What is the project status?",
        context=create_sample_context(),
    )


class SequenceClient:
    def __init__(self, outputs):
        self.outputs = list(outputs)
        self.calls = []

    def generate(self, request, timeout_seconds):
        self.calls.append((request, timeout_seconds))
        output = self.outputs.pop(0)
        if isinstance(output, BaseException):
            raise output
        return output


def valid_output(request):
    answer, grounded_item_ids = expected_mock_answer(request)
    return {
        "request_id": request.request_id,
        "answer": answer,
        "grounded_item_ids": grounded_item_ids,
        "confidence": 0.9,
        "prompt_version": request.prompt_version,
        "mode": "mock",
    }


def test_mock_client_is_the_default_and_needs_no_credentials():
    result = LLMAdapter().complete(make_request())

    assert result.mode == "mock"
    assert result.grounded_item_ids


def test_timeout_is_passed_to_client_and_transient_failures_are_retried():
    request = make_request()
    client = SequenceClient([TimeoutError("temporary"), valid_output(request)])
    adapter = LLMAdapter(
        client,
        timeout_seconds=1.25,
        max_retries=1,
        external_processing_enabled=True,
    )

    result = adapter.complete(request)

    assert result.request_id == request.request_id
    assert len(client.calls) == 2
    assert all(call[1] == 1.25 for call in client.calls)


def test_retry_count_is_bounded():
    client = SequenceClient([TimeoutError("first"), TimeoutError("second")])
    adapter = LLMAdapter(
        client,
        max_retries=1,
        external_processing_enabled=True,
    )

    with pytest.raises(LLMAdapterError, match="configured retries"):
        adapter.complete(make_request())

    assert len(client.calls) == 2


def test_malformed_json_is_rejected():
    adapter = LLMAdapter(
        SequenceClient(["not valid json"]),
        external_processing_enabled=True,
    )

    with pytest.raises(LLMAdapterError, match="malformed JSON"):
        adapter.complete(make_request())


def test_invalid_structured_output_is_rejected():
    request = make_request()
    output = valid_output(request)
    output["confidence"] = 2.0
    adapter = LLMAdapter(
        SequenceClient([output]),
        external_processing_enabled=True,
    )

    with pytest.raises(LLMAdapterError, match="invalid or unsafe"):
        adapter.complete(request)


def test_unknown_grounding_is_rejected():
    request = make_request()
    output = valid_output(request)
    output["grounded_item_ids"] = ["not-in-context"]
    adapter = LLMAdapter(
        SequenceClient([output]),
        external_processing_enabled=True,
    )

    with pytest.raises(LLMAdapterError, match="invalid or unsafe"):
        adapter.complete(request)


def test_unsafe_capture_claim_field_is_rejected():
    request = make_request()
    output = valid_output(request)
    output["capture_enabled"] = True
    adapter = LLMAdapter(
        SequenceClient([json.dumps(output)]),
        external_processing_enabled=True,
    )

    with pytest.raises(LLMAdapterError, match="invalid or unsafe"):
        adapter.complete(request)


def test_custom_clients_require_explicit_external_processing_opt_in():
    with pytest.raises(ValueError, match="external_processing_enabled=True"):
        LLMAdapter(SequenceClient([]))


class RecordingClient:
    def __init__(self, answer=None, error=None):
        self.request = None
        self.answer = answer
        self.error = error

    def generate(self, request, timeout_seconds):
        self.request = request
        if self.error is not None:
            raise self.error
        output = valid_output(request)
        if self.answer is not None:
            output["answer"] = self.answer
        return output


def make_sensitive_request():
    context = create_sample_context()
    sensitive_content = " | ".join(SENSITIVE_VALUES)
    sensitive_item = context.items[0].model_copy(
        update={"content": f"Dashboard details: {sensitive_content}"}
    )
    context = context.model_copy(
        update={"items": [sensitive_item, *context.items[1:]]}
    )
    return ReasoningRequest(
        request_id="privacy-test-001",
        question=f"Summarize this context: {sensitive_content}",
        context=context,
    )


def test_redacted_request_and_answer_are_used_with_custom_client():
    request = make_sensitive_request()
    client = RecordingClient()
    result = LLMAdapter(
        client,
        external_processing_enabled=True,
    ).complete(request)

    sent_request = client.request.model_dump_json()
    for sensitive_value in SENSITIVE_VALUES:
        assert sensitive_value not in sent_request
        assert sensitive_value not in result.answer
    assert "[REDACTED]" in sent_request
    assert client.request.context.items[0].item_id == request.context.items[0].item_id
    assert client.request.context.items[0].source == request.context.items[0].source
    assert "[REDACTED]" in result.answer


def test_sensitive_identifiers_are_redacted_without_breaking_references():
    request = make_sensitive_request()
    context = request.context.model_copy(
        update={
            "context_id": "context-person@example.org",
            "frame_id": "frame-person@example.org",
            "items": [
                request.context.items[0].model_copy(
                    update={
                        "item_id": "item-person@example.org",
                        "source": request.context.items[0].source.model_copy(
                            update={"source_id": "source-person@example.org"}
                        ),
                    }
                ),
                *request.context.items[1:],
            ],
        }
    )
    request = request.model_copy(
        update={
            "request_id": "person@example.org",
            "context": context,
        }
    )
    client = RecordingClient()

    LLMAdapter(
        client,
        external_processing_enabled=True,
    ).complete(request)

    sent_request = client.request.model_dump_json()
    assert "person@example.org" not in sent_request
    assert client.request.context.items[0].item_id == "[REDACTED]"
    assert (
        client.request.context.items[0].source.source_id
        == "[REDACTED]"
    )
    assert client.request.context.context_id == "[REDACTED]"
    assert client.request.context.frame_id == "[REDACTED]"
    assert client.request.request_id == "[REDACTED]"


def test_failed_client_processing_does_not_log_or_raise_sensitive_values(caplog):
    request = make_sensitive_request()
    client = RecordingClient(error=RuntimeError(" | ".join(SENSITIVE_VALUES)))
    adapter = LLMAdapter(
        client,
        external_processing_enabled=True,
    )

    with caplog.at_level(logging.INFO, logger="context_reasoning.llm_adapter"):
        with pytest.raises(LLMAdapterError) as error:
            adapter.complete(request)

    sent_request = client.request.model_dump_json()
    for sensitive_value in SENSITIVE_VALUES:
        assert sensitive_value not in sent_request
        assert sensitive_value not in caplog.text
        assert sensitive_value not in str(error.value)
    assert "LLM client failed" in caplog.text


def test_successful_processing_logs_do_not_include_sensitive_values(caplog):
    request = make_sensitive_request()
    client = RecordingClient()

    with caplog.at_level(logging.INFO, logger="context_reasoning.llm_adapter"):
        LLMAdapter(
            client,
            external_processing_enabled=True,
        ).complete(request)

    for sensitive_value in SENSITIVE_VALUES:
        assert sensitive_value not in caplog.text
    assert "LLM completion completed" in caplog.text