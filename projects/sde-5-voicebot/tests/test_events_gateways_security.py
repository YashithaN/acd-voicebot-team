"""Integration tests for W5 Batch 3 + 4: events, gateways, security, and health."""

from __future__ import annotations

import asyncio
import base64
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json
import logging

from fastapi.testclient import TestClient
import pytest

from backend.config import AppSettings, ConfigurationError, load_settings
from backend.events import (
    EventHistoryExpiredError,
    InMemoryEventRepository,
    SessionEventType,
)
from backend.gateways import (
    ComponentStatus,
    GatewayRegistry,
    MockAudioGateway,
    MockReasoningGateway,
    MockTranscriptionGateway,
    MockWorkflowGateway,
)
from backend.logging_utils import JsonLogFormatter
from backend.main import create_app
from backend.middleware import CORRELATION_ID_HEADER, REQUEST_ID_HEADER
from speech_to_text.adapter import SpeechToTextAdapter


class FakeClock:
    """Deterministic UTC clock for retention expiry and rate-limit tests."""

    def __init__(self, start: datetime | None = None) -> None:
        self.current = start or datetime(2026, 2, 1, 10, 0, 0, tzinfo=timezone.utc)

    def now(self) -> datetime:
        return self.current

    def advance(self, seconds: int) -> datetime:
        self.current = self.current + timedelta(seconds=seconds)
        return self.current


# --- Event Ordering, Isolation, Concurrency, Retention & Replay ---


def test_event_ordering_isolation_and_concurrent_publishing() -> None:
    clock = FakeClock()
    repo = InMemoryEventRepository(clock=clock.now)

    def publish_worker(args: tuple[str, int]) -> int:
        sid, idx = args
        ev = repo.publish(
            session_id=sid,
            event_type=SessionEventType.AUDIO_CHUNK_ACCEPTED,
            correlation_id=f"corr-{sid}-{idx}",
            payload={"idx": idx},
        )
        return ev.sequence_id

    tasks = [("sess-a", i) for i in range(15)] + [("sess-b", i) for i in range(10)]
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(publish_worker, tasks))

    events_a = repo.replay("sess-a", after_sequence=0)
    events_b = repo.replay("sess-b", after_sequence=0)

    assert [ev.sequence_id for ev in events_a] == list(range(1, 16))
    assert [ev.sequence_id for ev in events_b] == list(range(1, 11))
    assert all(ev.session_id == "sess-a" for ev in events_a)
    assert all(ev.session_id == "sess-b" for ev in events_b)
    assert len({ev.event_id for ev in events_a + events_b}) == 25


def test_event_retention_count_and_ttl_expiry_detected() -> None:
    clock = FakeClock()
    repo = InMemoryEventRepository(
        retention_max_per_session=3,
        retention_ttl_seconds=30,
        clock=clock.now,
    )

    for i in range(5):
        repo.publish(
            session_id="sess-ret",
            event_type=SessionEventType.AUDIO_CHUNK_ACCEPTED,
            correlation_id="corr-ret",
            payload={"i": i},
        )

    # Events 1 and 2 were evicted; retained are 3, 4, 5.
    with pytest.raises(EventHistoryExpiredError) as exp_err:
        repo.replay("sess-ret", after_sequence=1)
    assert exp_err.value.status_code == 410
    assert exp_err.value.details_redacted["earliest_available_sequence"] == 3

    # Exact boundary after_sequence=2 sees 3, 4, 5 without gaps.
    retained = repo.replay("sess-ret", after_sequence=2)
    assert [ev.sequence_id for ev in retained] == [3, 4, 5]

    # Advance past TTL -> remaining events expire.
    clock.advance(31)
    with pytest.raises(EventHistoryExpiredError):
        repo.replay("sess-ret", after_sequence=2)
    # Client already caught up to sequence 5 gets empty replay cleanly.
    assert repo.replay("sess-ret", after_sequence=5) == []


def test_sse_streaming_replay_reconnect_and_disconnect() -> None:
    app = create_app(settings=AppSettings(environment="test", mock_mode=True))

    with TestClient(app) as client:
        created = client.post(
            "/sessions", headers={CORRELATION_ID_HEADER: "corr-sse-1"}
        ).json()
        sid = created["session_id"]
        client.post(f"/sessions/{sid}/start")
        pcm = base64.b64encode(b"\x01\x00" * 16).decode("ascii")
        client.post(
            f"/sessions/{sid}/process",
            json={"chunk_id": "c-1", "sequence_id": 0, "audio_base64": pcm},
        )
        client.post(f"/sessions/{sid}/stop")

        # Initial SSE replay (follow=false)
        sse_first = client.get(
            f"/sessions/{sid}/events?follow=false",
            headers={CORRELATION_ID_HEADER: "corr-sse-replay"},
        )
        assert sse_first.status_code == 200
        assert sse_first.headers["content-type"].startswith("text/event-stream")
        assert sse_first.headers[CORRELATION_ID_HEADER] == "corr-sse-replay"

        first_ids = [
            int(line.split("id: ", 1)[1])
            for line in sse_first.text.splitlines()
            if line.startswith("id: ")
        ]
        assert first_ids == list(range(1, len(first_ids) + 1))
        assert len(first_ids) >= 6

        # Reconnect with Last-Event-ID halfway through -> no duplicates or missing IDs
        split_cursor = 3
        sse_reconnect = client.get(
            f"/sessions/{sid}/events",
            headers={"Last-Event-ID": str(split_cursor)},
        )
        assert sse_reconnect.status_code == 200
        reconnected_ids = [
            int(line.split("id: ", 1)[1])
            for line in sse_reconnect.text.splitlines()
            if line.startswith("id: ")
        ]
        assert reconnected_ids == list(range(split_cursor + 1, first_ids[-1] + 1))

        # JSON replay check
        history_resp = client.get(
            f"/sessions/{sid}/events/history",
            headers={"Last-Event-ID": str(split_cursor)},
        )
        assert history_resp.status_code == 200
        assert [ev["sequence_id"] for ev in history_resp.json()["events"]] == reconnected_ids


def test_sse_live_subscription_cleanup_on_disconnect() -> None:
    repo = InMemoryEventRepository()

    async def exercise_subscribe() -> None:
        loop = asyncio.get_running_loop()
        replayed, queue, replayed_through, unsubscribe = repo.subscribe_with_replay(
            "sess-live", after_sequence=0, loop=loop
        )
        assert replayed == []
        assert replayed_through == 0

        ev1 = repo.publish(
            session_id="sess-live",
            event_type=SessionEventType.SESSION_CREATED,
            correlation_id="corr-live",
            payload={"state": "created"},
        )
        got = await asyncio.wait_for(queue.get(), timeout=1.0)
        assert got is not None
        assert got.sequence_id == ev1.sequence_id

        unsubscribe()
        stream = repo._get_or_create_stream("sess-live")
        assert len(stream.subscribers) == 0

    asyncio.run(exercise_subscribe())


# --- End-to-End Mock Flow & Gateway Failure Handling ---


def test_end_to_end_audio_stt_reasoning_workflow_mock_flow() -> None:
    app = create_app(settings=AppSettings(environment="test", mock_mode=True))
    pcm = base64.b64encode(b"\x01\x00" * 32).decode("ascii")

    with TestClient(app) as client:
        sid = client.post(
            "/sessions", headers={CORRELATION_ID_HEADER: "corr-e2e"}
        ).json()["session_id"]
        client.post(f"/sessions/{sid}/start", headers={CORRELATION_ID_HEADER: "corr-e2e"})

        proc_resp = client.post(
            f"/sessions/{sid}/process",
            headers={CORRELATION_ID_HEADER: "corr-e2e-step"},
            json={
                "chunk_id": "chunk-e2e-1",
                "sequence_id": 0,
                "audio_base64": pcm,
                "context_opt_in": False,
                "auto_approve_mock": False,
            },
        )
        assert proc_resp.status_code == 200
        body = proc_resp.json()
        assert body["session_id"] == sid
        assert body["correlation_id"] == "corr-e2e-step"
        assert body["audio_accepted"] is True
        assert body["vad_speech_detected"] is True
        assert body["transcript_segment_count"] == 1
        assert body["reasoning"]["integration_mode"] == "mock_fallback"
        assert body["workflow"]["integration_mode"] == "mock_fallback"
        assert len(body["emitted_event_sequences"]) == 5

        history = client.get(f"/sessions/{sid}/events/history").json()["events"]
        event_types = [ev["event_type"] for ev in history]
        assert "session.created" in event_types
        assert "audio.chunk_accepted" in event_types
        assert "audio.vad_state" in event_types
        assert "transcript.event" in event_types
        assert "reasoning.completed" in event_types
        assert any(
            t in event_types
            for t in ("workflow.completed", "workflow.approval_requested")
        )
        assert any(ev["correlation_id"] == "corr-e2e-step" for ev in history)


def test_gateway_failure_handling_records_error_event_and_safe_envelope() -> None:
    class CrashingTranscriber(SpeechToTextAdapter):
        def transcribe(self, audio_chunk: dict):
            raise RuntimeError("Sensitive provider secret=sk-supersecret123456789")

    app = create_app(
        settings=AppSettings(environment="test", mock_mode=True),
        gateways=GatewayRegistry(
            audio=MockAudioGateway(),
            transcription=MockTranscriptionGateway(adapter=CrashingTranscriber()),
            reasoning=MockReasoningGateway(),
            workflow=MockWorkflowGateway(),
        ),
    )
    pcm = base64.b64encode(b"\x01\x00" * 16).decode("ascii")

    with TestClient(app) as client:
        sid = client.post("/sessions").json()["session_id"]
        client.post(f"/sessions/{sid}/start")

        # Bad audio alignment triggers W1 AudioError -> INVALID_INPUT
        unaligned = base64.b64encode(b"\x01\x02\x03").decode("ascii")
        bad_audio = client.post(
            f"/sessions/{sid}/process",
            headers={CORRELATION_ID_HEADER: "corr-bad-audio"},
            json={"chunk_id": "c-bad", "sequence_id": 0, "audio_base64": unaligned},
        )
        assert bad_audio.status_code == 400
        assert bad_audio.json()["code"] == "INVALID_INPUT"
        assert bad_audio.json()["correlation_id"] == "corr-bad-audio"

        # Crashing transcriber triggers W2 SpeechToTextError -> PROVIDER_ERROR without secret leak
        stt_fail = client.post(
            f"/sessions/{sid}/process",
            headers={CORRELATION_ID_HEADER: "corr-stt-fail"},
            json={"chunk_id": "c-fail", "sequence_id": 1, "audio_base64": pcm},
        )
        assert stt_fail.status_code == 502
        assert stt_fail.json()["code"] == "PROVIDER_ERROR"
        assert stt_fail.json()["retryable"] is True
        assert "sk-supersecret" not in stt_fail.text

        history = client.get(f"/sessions/{sid}/events/history").json()["events"]
        error_events = [ev for ev in history if ev["event_type"] == "session.error"]
        assert len(error_events) == 2


# --- Security: Auth, Rate Limiting, Size Limits & Redaction ---


def test_authorization_boundary_bearer_token_and_ownership() -> None:
    with pytest.raises(ConfigurationError):
        load_settings({"VOICEBOT_AUTH_MODE": "bearer_token"})

    app = create_app(
        settings=AppSettings(
            environment="test",
            mock_mode=True,
            auth_mode="bearer_token",
            local_auth_token="dev-local-token-123",
        )
    )
    with TestClient(app) as client:
        # Public probes stay accessible
        assert client.get("/health").status_code == 200
        assert client.get("/ready").status_code == 200

        # Missing or wrong Bearer token rejected with 401 PERMISSION_DENIED + correlation ID
        unauth = client.post(
            "/sessions", headers={CORRELATION_ID_HEADER: "corr-unauth"}
        )
        assert unauth.status_code == 401
        assert unauth.json()["code"] == "PERMISSION_DENIED"
        assert unauth.json()["correlation_id"] == "corr-unauth"

        wrong = client.post(
            "/sessions", headers={"Authorization": "Bearer wrong-token"}
        )
        assert wrong.status_code == 401

        # Valid token creates session for alice; bob cannot access it (403)
        alice_headers = {
            "Authorization": "Bearer dev-local-token-123",
            "X-Dev-User": "alice",
        }
        bob_headers = {
            "Authorization": "Bearer dev-local-token-123",
            "X-Dev-User": "bob",
        }
        sid = client.post("/sessions", headers=alice_headers).json()["session_id"]
        assert client.get(f"/sessions/{sid}", headers=alice_headers).status_code == 200

        forbidden = client.get(
            f"/sessions/{sid}",
            headers={**bob_headers, CORRELATION_ID_HEADER: "corr-forbid"},
        )
        assert forbidden.status_code == 403
        assert forbidden.json()["code"] == "PERMISSION_DENIED"
        assert forbidden.json()["correlation_id"] == "corr-forbid"


def test_rate_limiting_enforced_with_typed_429_response() -> None:
    clock = FakeClock()
    app = create_app(
        settings=AppSettings(
            environment="test",
            mock_mode=True,
            rate_limit_enabled=True,
            rate_limit_create_per_minute=2,
            rate_limit_lifecycle_per_minute=2,
        ),
        clock=clock.now,
    )
    with TestClient(app) as client:
        r1 = client.post("/sessions")
        r2 = client.post("/sessions")
        r3 = client.post("/sessions", headers={CORRELATION_ID_HEADER: "corr-rl-1"})

        assert r1.status_code == 201
        assert r2.status_code == 201
        assert r3.status_code == 429
        assert r3.json()["code"] == "PROVIDER_ERROR"
        assert r3.json()["retryable"] is True
        assert r3.json()["correlation_id"] == "corr-rl-1"
        assert "Retry-After" in r3.headers

        # Window expires cleanly after 61 seconds
        clock.advance(61)
        assert client.post("/sessions").status_code == 201


def test_malformed_and_oversized_requests_and_payloads() -> None:
    app = create_app(
        settings=AppSettings(
            environment="test",
            mock_mode=True,
            max_request_body_bytes=300,
            max_event_payload_bytes=200,
        )
    )
    with TestClient(app) as client:
        sid = client.post("/sessions").json()["session_id"]
        client.post(f"/sessions/{sid}/start")

        malformed = client.post(
            f"/sessions/{sid}/process",
            content=b"{bad json",
            headers={"Content-Type": "application/json"},
        )
        assert malformed.status_code == 422
        assert malformed.json()["code"] == "INVALID_INPUT"

        oversized = client.post(
            f"/sessions/{sid}/process",
            headers={CORRELATION_ID_HEADER: "corr-big"},
            json={
                "chunk_id": "c-big",
                "sequence_id": 0,
                "audio_base64": "A" * 500,
            },
        )
        assert oversized.status_code == 413
        assert oversized.json()["code"] == "INVALID_INPUT"
        assert oversized.json()["correlation_id"] == "corr-big"

    # Oversized event payload rejected directly at event store
    repo = app.state.event_repository
    with pytest.raises(Exception) as err:
        repo.publish(
            session_id=sid,
            event_type=SessionEventType.SESSION_ERROR,
            correlation_id="corr-evt-big",
            payload={"blob": "x" * 500},
        )
    assert getattr(err.value, "status_code", None) == 413


# --- Health Aggregation & Sensitive Log Redaction ---


def test_health_aggregation_distinguishes_mock_connected_awaiting_unavailable() -> None:
    class ConnectedReasoningGateway(MockReasoningGateway):
        def is_connected(self) -> bool:
            return True

        def status(self) -> ComponentStatus:
            return ComponentStatus(
                status="ready_connected",
                mode="production",
                detail="W3 context_reasoning connected.",
                connected=True,
                mock_fallback_available=False,
            )

    app = create_app(
        settings=AppSettings(environment="test", mock_mode=True),
        gateways=GatewayRegistry(reasoning=ConnectedReasoningGateway()),
    )
    with TestClient(app) as client:
        ready = client.get("/ready")

    assert ready.status_code == 200
    body = ready.json()
    assert body["status"] == "ready_partial"
    assert "reasoning" in body["connected_components"]
    assert "audio" in body["mock_components"]
    assert "transcription" in body["mock_components"]
    assert body["awaiting_connection"] == ["workflow"]
    assert body["unavailable_components"] == []
    assert body["event_repository_status"]["status"] == "ready_mock"


def test_structured_logs_redact_audio_transcripts_and_secrets(
    caplog: pytest.LogCaptureFixture,
) -> None:
    app = create_app(settings=AppSettings(environment="test", mock_mode=True))
    pcm = base64.b64encode(b"\x01\x00" * 16).decode("ascii")
    logger = logging.getLogger("voicebot.backend")
    logger.propagate = True
    try:
        with caplog.at_level(logging.INFO, logger="voicebot.backend"):
            with TestClient(app) as client:
                sid = client.post("/sessions").json()["session_id"]
                client.post(f"/sessions/{sid}/start")
                client.post(
                    f"/sessions/{sid}/process",
                    json={"chunk_id": "c-log", "sequence_id": 0, "audio_base64": pcm},
                )
            logger.info(
                "Audit check token=sk-secret99999999999999999",
                extra={
                    "extra_data": {
                        "audio_base64": pcm,
                        "transcript": "Hello, welcome to Academia AI",
                        "authorization": "Bearer secret-jwt-token",
                    }
                },
            )
    finally:
        logger.propagate = False

    formatter = JsonLogFormatter()
    serialized_logs = [formatter.format(rec) for rec in caplog.records]
    joined = "\n".join(serialized_logs)
    assert "Hello, welcome to Academia AI" not in joined
    assert "sk-secret99999999999999999" not in joined
    assert "secret-jwt-token" not in joined
    assert pcm not in joined
    assert all(isinstance(json.loads(line), dict) for line in serialized_logs)
