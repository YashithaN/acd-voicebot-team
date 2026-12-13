"""API routes for the W5 backend foundation."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Body, Header, Request, Response, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict

from backend.gateways import ComponentStatus
from backend.middleware import (
    CORRELATION_ID_HEADER,
    REQUEST_ID_HEADER,
    get_request_identifiers,
)
from backend.session_models import CreateSessionRequest, SessionResponse
from backend.sessions import SessionManager


router = APIRouter()


class HealthResponse(BaseModel):
    """Liveness response confirming the FastAPI application is running."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["ok"]
    app: str
    version: str
    environment: str
    mock_mode: bool
    request_id: str
    correlation_id: str


class ReadyResponse(BaseModel):
    """Readiness response distinguishing configured mocks from awaiting integrations."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["ready", "ready_partial", "not_ready"]
    mock_mode: bool
    ready_components: list[str]
    awaiting_connection: list[str]
    unavailable_components: list[str]
    components: dict[str, ComponentStatus]
    request_id: str
    correlation_id: str


@router.get("/health", response_model=HealthResponse, tags=["system"])
async def get_health(request: Request) -> HealthResponse:
    """Report application liveness and active mock-mode status."""
    settings = request.app.state.settings
    request_id, correlation_id = get_request_identifiers(request)
    return HealthResponse(
        status="ok",
        app=settings.app_name,
        version=settings.app_version,
        environment=settings.environment,
        mock_mode=settings.mock_mode,
        request_id=request_id,
        correlation_id=correlation_id,
    )


@router.get("/ready", response_model=ReadyResponse, tags=["system"])
async def get_ready(request: Request) -> ReadyResponse | JSONResponse:
    """Report component-level readiness without claiming unmerged modules are healthy."""
    settings = request.app.state.settings
    session_manager: SessionManager = request.app.state.session_manager
    request_id, correlation_id = get_request_identifiers(request)

    components = session_manager.readiness_components()
    ready_components = [
        name for name, item in components.items() if item.status == "ready_mock"
    ]
    awaiting_connection = [
        name
        for name, item in components.items()
        if item.status == "awaiting_connection"
    ]
    unavailable_components = [
        name for name, item in components.items() if item.status == "unavailable"
    ]

    if unavailable_components:
        overall_status: Literal["ready", "ready_partial", "not_ready"] = "not_ready"
        http_status = 503
    elif awaiting_connection:
        overall_status = "ready_partial"
        http_status = 200
    else:
        overall_status = "ready"
        http_status = 200

    payload = ReadyResponse(
        status=overall_status,
        mock_mode=settings.mock_mode,
        ready_components=ready_components,
        awaiting_connection=awaiting_connection,
        unavailable_components=unavailable_components,
        components=components,
        request_id=request_id,
        correlation_id=correlation_id,
    )

    if http_status != 200:
        return JSONResponse(
            status_code=http_status,
            content=payload.model_dump(mode="json"),
            headers={
                REQUEST_ID_HEADER: request_id,
                CORRELATION_ID_HEADER: correlation_id,
            },
        )
    return payload


@router.post(
    "/sessions",
    response_model=SessionResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["sessions"],
)
async def create_session(
    request: Request,
    response: Response,
    payload: CreateSessionRequest | None = Body(default=None),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> SessionResponse:
    """Create a new voicebot session in `created` state."""
    session_manager: SessionManager = request.app.state.session_manager
    request_id, correlation_id = get_request_identifiers(request)
    ttl_seconds = payload.ttl_seconds if payload is not None else None
    record, replayed = session_manager.create_session(
        correlation_id=correlation_id,
        ttl_seconds=ttl_seconds,
        idempotency_key=idempotency_key,
    )
    if replayed:
        response.status_code = status.HTTP_200_OK
    return SessionResponse.from_record(
        record, request_id=request_id, idempotent_replay=replayed
    )


@router.get("/sessions/{session_id}", response_model=SessionResponse, tags=["sessions"])
async def get_session(request: Request, session_id: str) -> SessionResponse:
    """Fetch an existing session by ID, reflecting expiry if elapsed."""
    session_manager: SessionManager = request.app.state.session_manager
    request_id, _ = get_request_identifiers(request)
    record = session_manager.get_session(session_id)
    return SessionResponse.from_record(record, request_id=request_id)


@router.post(
    "/sessions/{session_id}/start", response_model=SessionResponse, tags=["sessions"]
)
async def start_session(
    request: Request,
    session_id: str,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> SessionResponse:
    """Start a `created` session (`created -> active`), idempotently if `active`."""
    session_manager: SessionManager = request.app.state.session_manager
    request_id, _ = get_request_identifiers(request)
    record, replayed = session_manager.start_session(
        session_id, idempotency_key=idempotency_key
    )
    return SessionResponse.from_record(
        record, request_id=request_id, idempotent_replay=replayed
    )


@router.post(
    "/sessions/{session_id}/pause", response_model=SessionResponse, tags=["sessions"]
)
async def pause_session(
    request: Request,
    session_id: str,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> SessionResponse:
    """Pause an `active` session (`active -> paused`), idempotently if `paused`."""
    session_manager: SessionManager = request.app.state.session_manager
    request_id, _ = get_request_identifiers(request)
    record, replayed = session_manager.pause_session(
        session_id, idempotency_key=idempotency_key
    )
    return SessionResponse.from_record(
        record, request_id=request_id, idempotent_replay=replayed
    )


@router.post(
    "/sessions/{session_id}/resume", response_model=SessionResponse, tags=["sessions"]
)
async def resume_session(
    request: Request,
    session_id: str,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> SessionResponse:
    """Resume a `paused` session (`paused -> active`), idempotently if `active`."""
    session_manager: SessionManager = request.app.state.session_manager
    request_id, _ = get_request_identifiers(request)
    record, replayed = session_manager.resume_session(
        session_id, idempotency_key=idempotency_key
    )
    return SessionResponse.from_record(
        record, request_id=request_id, idempotent_replay=replayed
    )


@router.post(
    "/sessions/{session_id}/stop", response_model=SessionResponse, tags=["sessions"]
)
async def stop_session(
    request: Request,
    session_id: str,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> SessionResponse:
    """Stop a session (`-> stopping -> completed`), idempotently if `completed`."""
    session_manager: SessionManager = request.app.state.session_manager
    request_id, _ = get_request_identifiers(request)
    record, replayed = session_manager.stop_session(
        session_id, idempotency_key=idempotency_key
    )
    return SessionResponse.from_record(
        record, request_id=request_id, idempotent_replay=replayed
    )
