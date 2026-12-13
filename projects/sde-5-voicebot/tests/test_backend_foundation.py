"""Tests for the W5 FastAPI backend foundation."""

from __future__ import annotations

import json
import logging

from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel, Field
import pytest

from audio.device import DeviceError
from audio.schemas import AudioError
from backend.config import AppSettings, ConfigurationError, load_settings
from backend.errors import BackendError, NormalizedErrorCode, map_domain_error
from backend.gateways import ComponentStatus, GatewayRegistry, MockAudioGateway
from backend.logging_utils import JsonLogFormatter
from backend.main import create_app
from backend.middleware import CORRELATION_ID_HEADER, REQUEST_ID_HEADER
from speech_to_text.error_handler import SpeechToTextError


class _EchoModel(BaseModel):
    item_name: str = Field(min_length=2)
    count: int = Field(gt=0)


def _make_test_app() -> FastAPI:
    app = create_app(settings=AppSettings(environment="test", mock_mode=True))
    test_router = APIRouter()

    @test_router.post("/_test/validate")
    async def validate_payload(payload: _EchoModel) -> dict[str, object]:
        return {"ok": True, "item_name": payload.item_name}

    @test_router.get("/_test/backend-error")
    async def raise_backend_error() -> None:
        raise BackendError(
            NormalizedErrorCode.PERMISSION_DENIED,
            "Microphone permission is required.",
            retryable=False,
            status_code=403,
            details_redacted={"api_key": "sk-secret1234567890123456", "reason": "denied"},
        )

    @test_router.get("/_test/unhandled-error")
    async def raise_unhandled_error() -> None:
        raise RuntimeError(
            "Database failed with token=sk-secret1234567890123456 for user@example.com"
        )

    @test_router.get("/_test/stt-timeout")
    async def raise_stt_timeout() -> None:
        raise SpeechToTextError("Raw internal STT timeout detail", "TIMEOUT", True)

    app.include_router(test_router)
    return app


def test_mock_mode_startup_requires_no_credentials() -> None:
    settings = load_settings({})
    assert settings.mock_mode is True
    assert settings.host == "127.0.0.1"
    assert settings.port == 8000

    app = create_app(settings=settings)
    with TestClient(app) as client:
        response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["mock_mode"] is True


def test_invalid_configuration_fails_without_leaking_secrets() -> None:
    with pytest.raises(ConfigurationError) as port_exc:
        load_settings({"VOICEBOT_PORT": "99999"})
    assert "port" in str(port_exc.value).lower()

    with pytest.raises(ConfigurationError) as mode_exc:
        load_settings({"VOICEBOT_MOCK_MODE": "false"})
    assert "mock_mode" in str(mode_exc.value).lower()

    with pytest.raises(ConfigurationError) as bool_exc:
        load_settings({"VOICEBOT_MOCK_MODE": "sk-secret1234567890123456"})
    assert "sk-secret" not in str(bool_exc.value)


def test_health_endpoint() -> None:
    app = _make_test_app()
    with TestClient(app) as client:
        response = client.get("/health")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["mock_mode"] is True
    assert body["environment"] == "test"
    assert body["request_id"].startswith("req-")
    assert body["correlation_id"].startswith("corr-")
    assert response.headers[REQUEST_ID_HEADER] == body["request_id"]
    assert response.headers[CORRELATION_ID_HEADER] == body["correlation_id"]


def test_ready_endpoint_distinguishes_mock_and_awaiting_components() -> None:
    app = _make_test_app()
    with TestClient(app) as client:
        response = client.get("/ready")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ready_partial"
    assert body["mock_mode"] is True
    assert set(body["ready_components"]) == {
        "audio",
        "transcription",
        "session_repository",
    }
    assert set(body["awaiting_connection"]) == {"reasoning", "workflow"}
    assert body["unavailable_components"] == []
    assert body["components"]["audio"]["status"] == "ready_mock"
    assert body["components"]["transcription"]["status"] == "ready_mock"
    assert body["components"]["reasoning"]["status"] == "awaiting_connection"
    assert body["components"]["workflow"]["status"] == "awaiting_connection"


def test_ready_endpoint_returns_503_when_component_unavailable() -> None:
    class FailingAudioGateway(MockAudioGateway):
        def status(self) -> ComponentStatus:
            return ComponentStatus(
                status="unavailable",
                mode="mock",
                detail="Audio mock device unavailable.",
            )

    app = create_app(
        settings=AppSettings(environment="test", mock_mode=True),
        gateways=GatewayRegistry(audio=FailingAudioGateway()),
    )
    with TestClient(app) as client:
        response = client.get("/ready")

    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "not_ready"
    assert body["unavailable_components"] == ["audio"]


def test_correlation_id_propagation_and_sanitization(caplog: pytest.LogCaptureFixture) -> None:
    app = _make_test_app()
    logger = logging.getLogger("voicebot.backend")
    logger.propagate = True
    try:
        with caplog.at_level(logging.INFO, logger="voicebot.backend"):
            with TestClient(app) as client:
                valid_resp = client.get(
                    "/health", headers={CORRELATION_ID_HEADER: "corr-client-42"}
                )
                invalid_resp = client.get(
                    "/health", headers={CORRELATION_ID_HEADER: "bad header with spaces!"}
                )
    finally:
        logger.propagate = False

    assert valid_resp.status_code == 200
    assert valid_resp.headers[CORRELATION_ID_HEADER] == "corr-client-42"
    assert valid_resp.json()["correlation_id"] == "corr-client-42"
    assert valid_resp.headers[REQUEST_ID_HEADER].startswith("req-")

    assert invalid_resp.status_code == 200
    assert invalid_resp.headers[CORRELATION_ID_HEADER].startswith("corr-")
    assert invalid_resp.headers[CORRELATION_ID_HEADER] != "bad header with spaces!"

    formatter = JsonLogFormatter()
    formatted_records = [json.loads(formatter.format(rec)) for rec in caplog.records]
    assert formatted_records
    assert all("request_id" in item and "correlation_id" in item for item in formatted_records)


def test_typed_validation_error_and_malformed_requests() -> None:
    app = _make_test_app()
    with TestClient(app) as client:
        bad_payload = client.post(
            "/_test/validate",
            json={"item_name": "x", "count": 0},
            headers={CORRELATION_ID_HEADER: "corr-val-1"},
        )
        malformed_json = client.post(
            "/_test/validate",
            content=b"{not-valid-json",
            headers={"Content-Type": "application/json"},
        )
        not_found = client.get("/does-not-exist")

    assert bad_payload.status_code == 422
    body = bad_payload.json()
    assert body["code"] == "INVALID_INPUT"
    assert body["message"] == body["message_safe_for_user"]
    assert body["retryable"] is False
    assert body["correlation_id"] == "corr-val-1"
    assert body["request_id"].startswith("req-")
    assert "body.item_name" in body["details_redacted"]["invalid_fields"]
    assert "body.count" in body["details_redacted"]["invalid_fields"]

    assert malformed_json.status_code == 422
    assert malformed_json.json()["code"] == "INVALID_INPUT"
    assert malformed_json.headers[REQUEST_ID_HEADER].startswith("req-")

    assert not_found.status_code == 404
    assert not_found.json()["code"] == "INVALID_INPUT"
    assert not_found.json()["retryable"] is False


def test_safe_error_envelope_redacts_secrets_and_hides_internals() -> None:
    app = _make_test_app()
    with TestClient(app, raise_server_exceptions=False) as client:
        handled = client.get(
            "/_test/backend-error",
            headers={CORRELATION_ID_HEADER: "corr-err-1"},
        )
        unhandled = client.get(
            "/_test/unhandled-error",
            headers={CORRELATION_ID_HEADER: "corr-err-2"},
        )
        stt_timeout = client.get("/_test/stt-timeout")

    assert handled.status_code == 403
    handled_body = handled.json()
    assert handled_body["code"] == "PERMISSION_DENIED"
    assert handled_body["message"] == handled_body["message_safe_for_user"]
    assert handled_body["retryable"] is False
    assert handled_body["correlation_id"] == "corr-err-1"
    assert handled_body["details_redacted"]["api_key"] == "[REDACTED]"

    assert unhandled.status_code == 500
    unhandled_body = unhandled.json()
    assert unhandled_body["code"] == "INTERNAL_ERROR"
    assert unhandled_body["retryable"] is False
    assert unhandled_body["correlation_id"] == "corr-err-2"
    assert "sk-secret" not in unhandled.text
    assert "user@example.com" not in unhandled.text
    assert "RuntimeError" not in unhandled.text

    assert stt_timeout.status_code == 504
    stt_body = stt_timeout.json()
    assert stt_body["code"] == "TIMEOUT"
    assert stt_body["retryable"] is True
    assert "Raw internal STT timeout detail" not in stt_timeout.text


def test_domain_error_mapper_covers_w1_w2_w3_w4() -> None:
    assert map_domain_error(DeviceError("Microphone permission denied.")).code == NormalizedErrorCode.PERMISSION_DENIED
    assert map_domain_error(AudioError("Bad frame")).code == NormalizedErrorCode.INVALID_INPUT
    assert map_domain_error(SpeechToTextError("x", "PROVIDER_ERROR", True)).code == NormalizedErrorCode.PROVIDER_ERROR

    ConsentRevokedError = type("ConsentRevokedError", (RuntimeError,), {})
    assert map_domain_error(ConsentRevokedError("revoked")).code == NormalizedErrorCode.PERMISSION_DENIED

    class FakeWorkflowError(Exception):
        def __init__(self, error_code: str) -> None:
            super().__init__("internal")
            self.error_code = error_code

    assert map_domain_error(FakeWorkflowError("APPROVAL_EXPIRED")).code == NormalizedErrorCode.TIMEOUT
    assert map_domain_error(FakeWorkflowError("POLICY_VIOLATION")).code == NormalizedErrorCode.PERMISSION_DENIED
    assert map_domain_error(FakeWorkflowError("EXECUTION_ERROR")).retryable is True
