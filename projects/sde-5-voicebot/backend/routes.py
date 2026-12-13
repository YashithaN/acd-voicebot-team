"""API routes for system health, session lifecycle, events, and mock pipeline."""

from __future__ import annotations

import asyncio
from typing import AsyncIterator, Literal

from fastapi import APIRouter, Body, Header, Query, Request, Response, status
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict

from backend.events import SessionEvent, parse_sequence_cursor
from backend.gateways import ComponentStatus
from backend.middleware import (
    CORRELATION_ID_HEADER,
    REQUEST_ID_HEADER,
    get_request_identifiers,
)
from backend.security import (
    assert_session_owner,
    authenticate_request,
    enforce_rate_limit,
)
from backend.session_models import (
    CreateSessionRequest,
    SessionResponse,
    TERMINAL_STATES,
)
from backend.sessions import (
    ProcessAudioRequest,
    ProcessAudioResponse,
    SessionManager,
)


router = APIRouter()

SESSION_OPENAPI_EXAMPLE = {
    "session_id": "sess-example123",
    "state": "active",
    "created_at": "2026-12-14T10:00:00Z",
    "updated_at": "2026-12-14T10:01:00Z",
    "expires_at": "2026-12-14T10:30:00Z",
    "correlation_id": "corr-example123",
    "version": 2,
    "mock_mode": True,
    "request_id": "req-example123",
    "idempotent_replay": False,
}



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
    """Readiness response distinguishing mock, connected, awaiting, and unavailable modules."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["ready", "ready_partial", "not_ready"]
    mock_mode: bool
    ready_components: list[str]
    mock_components: list[str]
    connected_components: list[str]
    awaiting_connection: list[str]
    unavailable_components: list[str]
    components: dict[str, ComponentStatus]
    event_repository_status: ComponentStatus
    request_id: str
    correlation_id: str


class EventReplayResponse(BaseModel):
    """JSON replay response for session event history."""

    model_config = ConfigDict(extra="forbid")

    session_id: str
    after_sequence: int
    events: list[SessionEvent]
    request_id: str
    correlation_id: str


@router.get(
    "/health",
    response_model=HealthResponse,
    tags=["system"],
    responses={
        200: {
            "description": "Application is live",
            "content": {
                "application/json": {
                    "example": {
                        "status": "ok",
                        "app": "voicebot-backend",
                        "version": "0.1.0",
                        "environment": "development",
                        "mock_mode": True,
                        "request_id": "req-example123",
                        "correlation_id": "corr-example123",
                    }
                }
            },
        }
    },
)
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


@router.get(
    "/ready",
    response_model=ReadyResponse,
    tags=["system"],
    responses={
        200: {"description": "Application readiness status, including partial mock readiness"},
        503: {"description": "One or more required components are unavailable"},
    },
)
async def get_ready(request: Request) -> ReadyResponse | JSONResponse:
    """Aggregate readiness across audio, STT, reasoning, workflow, and stores."""
    settings = request.app.state.settings
    session_manager: SessionManager = request.app.state.session_manager
    request_id, correlation_id = get_request_identifiers(request)

    components = session_manager.readiness_components()
    event_status = session_manager.event_repository.status()

    mock_components = [
        name for name, item in components.items() if item.status == "ready_mock"
    ]
    connected_components = [
        name
        for name, item in components.items()
        if item.status == "ready_connected" or item.connected
    ]
    ready_components = [
        name
        for name, item in components.items()
        if item.status in {"ready_mock", "ready_connected"}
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
        mock_components=mock_components,
        connected_components=connected_components,
        awaiting_connection=awaiting_connection,
        unavailable_components=unavailable_components,
        components=components,
        event_repository_status=event_status,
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
    responses={
        201: {
            "description": "Session created successfully",
            "content": {
                "application/json": {
                    "example": {
                        "session_id": "sess-example123",
                        "state": "created",
                        "created_at": "2026-12-14T10:00:00Z",
                        "updated_at": "2026-12-14T10:00:00Z",
                        "expires_at": "2026-12-14T10:30:00Z",
                        "correlation_id": "corr-example123",
                        "version": 1,
                        "mock_mode": True,
                        "request_id": "req-example123",
                        "idempotent_replay": False
                    }
                }
            },
        },
        401: {"description": "Authentication failed"},
        422: {"description": "Invalid request payload"},
        429: {"description": "Rate limit exceeded"},
    },
)
async def create_session(
    request: Request,
    response: Response,
    payload: CreateSessionRequest | None = Body(
    default=None,
    examples=[
        {"ttl_seconds": 1800},
        {"ttl_seconds": 3600},
    ],
),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> SessionResponse:
    """Create a new voicebot session in `created` state."""
    principal = authenticate_request(request)
    enforce_rate_limit(request, "create", principal)
    session_manager: SessionManager = request.app.state.session_manager
    request_id, correlation_id = get_request_identifiers(request)
    ttl_seconds = payload.ttl_seconds if payload is not None else None
    record, replayed = session_manager.create_session(
        correlation_id=correlation_id,
        ttl_seconds=ttl_seconds,
        idempotency_key=idempotency_key,
        owner_id=principal.principal_id,
    )
    if replayed:
        response.status_code = status.HTTP_200_OK
    return SessionResponse.from_record(
        record, request_id=request_id, idempotent_replay=replayed
    )


@router.get(
    "/sessions/{session_id}",
    response_model=SessionResponse,
    tags=["sessions"],
    responses={
        200: {
            "description": "Session retrieved",
            "content": {"application/json": {"example": SESSION_OPENAPI_EXAMPLE}},
        },
        401: {"description": "Authentication failed"},
        404: {"description": "Session not found"},
    },
)
async def get_session(request: Request, session_id: str) -> SessionResponse:
    """Fetch an existing session by ID, reflecting expiry if elapsed."""
    principal = authenticate_request(request)
    enforce_rate_limit(request, "lifecycle", principal)
    session_manager: SessionManager = request.app.state.session_manager
    request_id, _ = get_request_identifiers(request)
    record = session_manager.get_session(session_id)
    assert_session_owner(record.owner_id, principal, session_id)
    return SessionResponse.from_record(record, request_id=request_id)


@router.post(
    "/sessions/{session_id}/start",
    response_model=SessionResponse,
    tags=["sessions"],
    responses={
        200: {
            "description": "Start a created session",
            "content": {"application/json": {"example": {'session_id': 'sess-example123', 'state': 'active', 'created_at': '2026-12-14T10:00:00Z', 'updated_at': '2026-12-14T10:01:00Z', 'expires_at': '2026-12-14T10:30:00Z', 'correlation_id': 'corr-example123', 'version': 2, 'mock_mode': True, 'request_id': 'req-example123', 'idempotent_replay': False}}},
        },
        401: {"description": "Authentication failed"},
        404: {"description": "Session not found"},
        409: {"description": "Invalid session state transition"},
        429: {"description": "Rate limit exceeded"},
    },
)
async def start_session(
    request: Request,
    session_id: str,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> SessionResponse:
    """Start a `created` session (`created -> active`), idempotently if `active`."""
    principal = authenticate_request(request)
    enforce_rate_limit(request, "lifecycle", principal)
    session_manager: SessionManager = request.app.state.session_manager
    request_id, correlation_id = get_request_identifiers(request)
    existing = session_manager.get_session(session_id)
    assert_session_owner(existing.owner_id, principal, session_id)
    record, replayed = session_manager.start_session(
        session_id, idempotency_key=idempotency_key, correlation_id=correlation_id
    )
    return SessionResponse.from_record(
        record, request_id=request_id, idempotent_replay=replayed
    )


@router.post(
    "/sessions/{session_id}/pause",
    response_model=SessionResponse,
    tags=["sessions"],
    responses={
        200: {
            "description": "Pause an active session",
            "content": {"application/json": {"example": {'session_id': 'sess-example123', 'state': 'paused', 'created_at': '2026-12-14T10:00:00Z', 'updated_at': '2026-12-14T10:01:00Z', 'expires_at': '2026-12-14T10:30:00Z', 'correlation_id': 'corr-example123', 'version': 3, 'mock_mode': True, 'request_id': 'req-example123', 'idempotent_replay': False}}},
        },
        401: {"description": "Authentication failed"},
        404: {"description": "Session not found"},
        409: {"description": "Invalid session state transition"},
        429: {"description": "Rate limit exceeded"},
    },
)
async def pause_session(
    request: Request,
    session_id: str,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> SessionResponse:
    """Pause an `active` session (`active -> paused`), idempotently if `paused`."""
    principal = authenticate_request(request)
    enforce_rate_limit(request, "lifecycle", principal)
    session_manager: SessionManager = request.app.state.session_manager
    request_id, correlation_id = get_request_identifiers(request)
    existing = session_manager.get_session(session_id)
    assert_session_owner(existing.owner_id, principal, session_id)
    record, replayed = session_manager.pause_session(
        session_id, idempotency_key=idempotency_key, correlation_id=correlation_id
    )
    return SessionResponse.from_record(
        record, request_id=request_id, idempotent_replay=replayed
    )


@router.post(
    "/sessions/{session_id}/resume",
    response_model=SessionResponse,
    tags=["sessions"],
    responses={
        200: {
            "description": "Resume a paused session",
            "content": {"application/json": {"example": {'session_id': 'sess-example123', 'state': 'active', 'created_at': '2026-12-14T10:00:00Z', 'updated_at': '2026-12-14T10:01:00Z', 'expires_at': '2026-12-14T10:30:00Z', 'correlation_id': 'corr-example123', 'version': 4, 'mock_mode': True, 'request_id': 'req-example123', 'idempotent_replay': False}}},
        },
        401: {"description": "Authentication failed"},
        404: {"description": "Session not found"},
        409: {"description": "Invalid session state transition"},
        429: {"description": "Rate limit exceeded"},
    },
)
async def resume_session(
    request: Request,
    session_id: str,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> SessionResponse:
    """Resume a `paused` session (`paused -> active`), idempotently if `active`."""
    principal = authenticate_request(request)
    enforce_rate_limit(request, "lifecycle", principal)
    session_manager: SessionManager = request.app.state.session_manager
    request_id, correlation_id = get_request_identifiers(request)
    existing = session_manager.get_session(session_id)
    assert_session_owner(existing.owner_id, principal, session_id)
    record, replayed = session_manager.resume_session(
        session_id, idempotency_key=idempotency_key, correlation_id=correlation_id
    )
    return SessionResponse.from_record(
        record, request_id=request_id, idempotent_replay=replayed
    )


@router.post(
    "/sessions/{session_id}/stop",
    response_model=SessionResponse,
    tags=["sessions"],
    responses={
        200: {
            "description": "Stop a session and complete cleanup",
            "content": {"application/json": {"example": {'session_id': 'sess-example123', 'state': 'completed', 'created_at': '2026-12-14T10:00:00Z', 'updated_at': '2026-12-14T10:01:00Z', 'expires_at': '2026-12-14T10:30:00Z', 'correlation_id': 'corr-example123', 'version': 6, 'mock_mode': True, 'request_id': 'req-example123', 'idempotent_replay': False}}},
        },
        401: {"description": "Authentication failed"},
        404: {"description": "Session not found"},
        409: {"description": "Invalid session state transition"},
        429: {"description": "Rate limit exceeded"},
    },
)
async def stop_session(
    request: Request,
    session_id: str,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> SessionResponse:
    """Stop a session (`-> stopping -> completed`), idempotently if `completed`."""
    principal = authenticate_request(request)
    enforce_rate_limit(request, "lifecycle", principal)
    session_manager: SessionManager = request.app.state.session_manager
    request_id, correlation_id = get_request_identifiers(request)
    existing = session_manager.get_session(session_id)
    assert_session_owner(existing.owner_id, principal, session_id)
    record, replayed = session_manager.stop_session(
        session_id, idempotency_key=idempotency_key, correlation_id=correlation_id
    )
    return SessionResponse.from_record(
        record, request_id=request_id, idempotent_replay=replayed
    )


@router.post(
    "/sessions/{session_id}/process",
    response_model=ProcessAudioResponse,
    tags=["pipeline"],
    responses={
        200: {"description": "Audio processed through audio, transcription, reasoning and workflow gateways"},
        401: {"description": "Authentication failed"},
        404: {"description": "Session not found"},
        409: {"description": "Session must be active to process audio"},
        422: {"description": "Invalid audio processing request"},
        429: {"description": "Rate limit exceeded"},
    },
)
async def process_mock_audio(
    request: Request,
    session_id: str,
    payload: ProcessAudioRequest = Body(
        ...,
        examples=[
            {
                "chunk_id": "chunk-001",
                "sequence_id": 1,
                "audio_base64": "AA==",
                "sample_rate": 16000,
                "channels": 1,
                "sample_width": 2,
                "timestamp": 0.0,
                "audio_level": 0.8,
                "duration_ms": 300,
                "context_opt_in": False,
                "auto_approve_mock": False,
            }
        ],
    ),
) -> ProcessAudioResponse:
    """Execute end-to-end Audio -> STT -> Reasoning -> Workflow mock pipeline."""
    principal = authenticate_request(request)
    enforce_rate_limit(request, "lifecycle", principal)
    session_manager: SessionManager = request.app.state.session_manager
    request_id, correlation_id = get_request_identifiers(request)
    existing = session_manager.get_session(session_id)
    assert_session_owner(existing.owner_id, principal, session_id)
    return session_manager.process_mock_audio(
        session_id=session_id,
        request_id=request_id,
        correlation_id=correlation_id,
        payload=payload,
    )


@router.get(
    "/sessions/{session_id}/events/history",
    response_model=EventReplayResponse,
    tags=["events"],
    responses={
        200: {
            "description": "Ordered retained event history",
            "content": {
                "application/json": {
                    "example": {
                        "session_id": "sess-example123",
                        "after_sequence": 0,
                        "events": [
                            {
                                "event_id": "evt-example123",
                                "session_id": "sess-example123",
                                "sequence_id": 1,
                                "event_type": "session.created",
                                "timestamp": "2026-12-14T10:00:00Z",
                                "correlation_id": "corr-example123",
                                "payload": {
                                    "state": "created",
                                    "version": 1,
                                    "mock_mode": True,
                                },
                            }
                        ],
                        "request_id": "req-example123",
                        "correlation_id": "corr-example123",
                    }
                }
            },
        },
        401: {"description": "Authentication failed"},
        404: {"description": "Session not found"},
        410: {"description": "Requested event history has expired"},
    },
)
async def get_event_history(
    request: Request,
    session_id: str,
    after_sequence: int | None = Query(default=None, ge=0),
    last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
) -> EventReplayResponse:
    """Return ordered retained events after the supplied sequence cursor."""
    principal = authenticate_request(request)
    enforce_rate_limit(request, "lifecycle", principal)
    session_manager: SessionManager = request.app.state.session_manager
    request_id, correlation_id = get_request_identifiers(request)
    existing = session_manager.get_session(session_id)
    assert_session_owner(existing.owner_id, principal, session_id)

    cursor = parse_sequence_cursor(last_event_id, after_sequence)
    events = session_manager.event_repository.replay(session_id, after_sequence=cursor)
    return EventReplayResponse(
        session_id=session_id,
        after_sequence=cursor,
        events=events,
        request_id=request_id,
        correlation_id=correlation_id,
    )


@router.get(
    "/sessions/{session_id}/events",
    tags=["events"],
    responses={
        200: {
            "description": "Server-Sent Events stream. Resume with Last-Event-ID or after_sequence.",
            "content": {
                "text/event-stream": {
                    "example": (
                        "id: 1\\n"
                        "event: session.created\\n"
                        'data: {"sequence_id":1,"event_type":"session.created"}\\n\\n'
                    )
                }
            },
        },
        401: {"description": "Authentication failed"},
        404: {"description": "Session not found"},
        410: {"description": "Requested event history has expired"},
    },
)
async def stream_session_events(
    request: Request,
    session_id: str,
    after_sequence: int | None = Query(default=None, ge=0),
    follow: bool = Query(default=True),
    max_events: int | None = Query(default=None, ge=1, le=1000),
    last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
) -> StreamingResponse:
    """Stream ordered session events over SSE with Last-Event-ID replay."""
    principal = authenticate_request(request)
    enforce_rate_limit(request, "lifecycle", principal)
    session_manager: SessionManager = request.app.state.session_manager
    request_id, correlation_id = get_request_identifiers(request)
    session = session_manager.get_session(session_id)
    assert_session_owner(session.owner_id, principal, session_id)

    cursor = parse_sequence_cursor(last_event_id, after_sequence)
    loop = asyncio.get_running_loop()
    replayed, queue, replayed_through, unsubscribe = (
        session_manager.event_repository.subscribe_with_replay(
            session_id, after_sequence=cursor, loop=loop
        )
    )

    async def event_stream() -> AsyncIterator[str]:
        sent = 0
        last_sent_seq = replayed_through
        try:
            for event in replayed:
                if await request.is_disconnected():
                    return
                yield event.to_sse_frame()
                last_sent_seq = max(last_sent_seq, event.sequence_id)
                sent += 1
                if max_events is not None and sent >= max_events:
                    return

            if not follow or session.state in TERMINAL_STATES:
                return

            while True:
                if await request.is_disconnected():
                    return
                try:
                    live_event = await asyncio.wait_for(queue.get(), timeout=1.0)
                except asyncio.TimeoutError:
                    current = session_manager.get_session(session_id)
                    if current.state in TERMINAL_STATES:
                        return
                    yield ": keepalive\n\n"
                    continue

                if live_event is None:
                    return
                if live_event.sequence_id <= last_sent_seq:
                    continue
                last_sent_seq = live_event.sequence_id
                yield live_event.to_sse_frame()
                sent += 1
                if max_events is not None and sent >= max_events:
                    return
        except asyncio.CancelledError:
            return
        finally:
            unsubscribe()

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            REQUEST_ID_HEADER: request_id,
            CORRELATION_ID_HEADER: correlation_id,
        },
    )
