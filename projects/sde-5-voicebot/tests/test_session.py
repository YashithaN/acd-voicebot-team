"""Tests for consent-scoped context ownership and invalidation."""

import logging
from threading import Event, Thread

import pytest

from context_reasoning.capture_adapter import (
    CaptureConfig,
    MockVisionAdapter,
    OptInCaptureAdapter,
)
from context_reasoning.context_builder import ContextBuilder
from context_reasoning.llm_adapter import LLMAdapter
from context_reasoning.schemas import ReasoningRequest
from context_reasoning.session import ConsentRevokedError, ContextSession


def make_capture(vision_adapter=None):
    return OptInCaptureAdapter(
        vision_adapter or MockVisionAdapter("Project status: in progress"),
        CaptureConfig(enabled=True),
    )


def test_context_session_starts_without_consent():
    session = ContextSession()

    assert session.consented is False
    with pytest.raises(ConsentRevokedError, match="not active"):
        session.require_consent()


def test_revocation_clears_issued_context_and_adapter_bookkeeping():
    capture = make_capture()
    capture.opt_in()
    context = capture.process_frame(b"synthetic", "frame-001", 10.0)

    assert context is not None
    bounded_context = ContextBuilder().build(context)
    assert "_consent_session" not in bounded_context.model_dump()
    capture.opt_out()

    assert context.items == []
    assert context.context_id == "[REVOKED]"
    assert context.frame_id == "[REVOKED]"
    assert bounded_context.items == []
    assert bounded_context.context_id == "[REVOKED]"
    assert capture._last_sample_timestamp is None
    assert capture._latest_frame_timestamp is None
    assert capture._seen_frame_ids == set()
    with pytest.raises(ConsentRevokedError, match="not active"):
        capture.session.context_generation(context)


def test_revoked_context_cannot_be_reused_after_fresh_opt_in():
    capture = make_capture()
    capture.opt_in()
    old_context = capture.process_frame(b"synthetic", "frame-001", 10.0)
    assert old_context is not None

    capture.opt_out()
    capture.opt_in()

    with pytest.raises(ConsentRevokedError, match="not active"):
        ContextBuilder().build(old_context)

    request = ReasoningRequest(
        request_id="stale-context",
        question="What is the project status?",
        context=old_context,
    )
    with pytest.raises(ConsentRevokedError, match="not active"):
        LLMAdapter().complete(request)


def test_repeated_revocation_is_safe_and_does_not_log_sensitive_text(caplog):
    capture = make_capture(
        MockVisionAdapter("Contact person@example.org about the status")
    )
    capture.opt_in()
    context = capture.process_frame(b"synthetic", "frame-001", 0.0)
    assert context is not None

    with caplog.at_level(logging.INFO, logger="context_reasoning.session"):
        capture.opt_out()
        capture.opt_out()

    assert context.items == []
    assert caplog.text.count("Capture consent revoked") == 2
    assert "person@example.org" not in caplog.text


def test_revocation_during_frame_processing_discards_new_context():
    started = Event()
    resume = Event()

    class BlockingVisionAdapter:
        def process(self, frame_data, frame_id):
            started.set()
            assert resume.wait(timeout=2)
            return MockVisionAdapter().process(frame_data, frame_id)

    capture = make_capture(BlockingVisionAdapter())
    capture.opt_in()
    errors = []

    def process():
        try:
            capture.process_frame(b"synthetic", "frame-001", 0.0)
        except Exception as error:
            errors.append(error)

    worker = Thread(target=process)
    worker.start()
    assert started.wait(timeout=2)
    capture.opt_out()
    resume.set()
    worker.join(timeout=2)

    assert not worker.is_alive()
    assert len(errors) == 1
    assert isinstance(errors[0], ConsentRevokedError)


def test_revocation_during_reasoning_invalidates_request_and_drops_result():
    started = Event()
    resume = Event()

    class BlockingClient:
        request = None

        def generate(self, request, timeout_seconds):
            self.request = request
            output = {
                "request_id": request.request_id,
                "answer": "The project is in progress.",
                "grounded_item_ids": [request.context.items[0].item_id],
                "confidence": 0.9,
                "prompt_version": request.prompt_version,
                "mode": "mock",
            }
            started.set()
            assert resume.wait(timeout=2)
            return output

    capture = make_capture(
        MockVisionAdapter("Project status: in progress person@example.org")
    )
    capture.opt_in()
    context = capture.process_frame(b"synthetic", "frame-001", 0.0)
    assert context is not None
    request = ReasoningRequest(
        request_id="active-reasoning",
        question="What is the project status?",
        context=context,
    )
    client = BlockingClient()
    adapter = LLMAdapter(client, external_processing_enabled=True)
    results = []
    errors = []

    def reason():
        try:
            results.append(adapter.complete(request))
        except Exception as error:
            errors.append(error)

    worker = Thread(target=reason)
    worker.start()
    assert started.wait(timeout=2)

    capture.opt_out()

    assert client.request.question == "[REVOKED]"
    assert client.request.context.items == []
    resume.set()
    worker.join(timeout=2)

    assert not worker.is_alive()
    assert results == []
    assert len(errors) == 1
    assert isinstance(errors[0], ConsentRevokedError)
