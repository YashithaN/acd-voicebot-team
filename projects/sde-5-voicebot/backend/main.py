"""FastAPI application factory and ASGI entry point for W5."""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import AsyncIterator, Callable

from fastapi import FastAPI

from backend.config import AppSettings, load_settings
from backend.errors import register_exception_handlers
from backend.events import InMemoryEventRepository
from backend.gateways import GatewayRegistry
from backend.logging_utils import configure_logging
from backend.middleware import RequestContextMiddleware
from backend.repository import InMemorySessionRepository
from backend.routes import router
from backend.security import InMemoryRateLimiter
from backend.session_models import Clock, SessionRecord
from backend.sessions import SessionManager


def create_app(
    settings: AppSettings | None = None,
    gateways: GatewayRegistry | None = None,
    repository: InMemorySessionRepository | None = None,
    clock: Clock | None = None,
    on_stop_cleanup: Callable[[SessionRecord], None] | None = None,
    event_repository: InMemoryEventRepository | None = None,
    rate_limiter: InMemoryRateLimiter | None = None,
) -> FastAPI:
    """Create and configure the W5 FastAPI application in mock mode by default."""
    resolved_settings = settings if settings is not None else load_settings()
    logger = configure_logging(resolved_settings.log_level)

    resolved_gateways = gateways or GatewayRegistry(
        buffer_capacity=resolved_settings.max_audio_buffer_chunks
    )
    resolved_repository = repository or InMemorySessionRepository()
    resolved_events = event_repository or InMemoryEventRepository(
        retention_max_per_session=resolved_settings.event_retention_max_per_session,
        retention_ttl_seconds=resolved_settings.event_retention_ttl_seconds,
        max_payload_bytes=resolved_settings.max_event_payload_bytes,
        clock=clock,
    )
    resolved_limiter = rate_limiter or InMemoryRateLimiter(clock=clock)
    session_manager = SessionManager(
        settings=resolved_settings,
        repository=resolved_repository,
        gateways=resolved_gateways,
        clock=clock,
        on_stop_cleanup=on_stop_cleanup,
        event_repository=resolved_events,
    )

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        logger.info(
            "Backend starting",
            extra={
                "extra_data": {
                    "environment": resolved_settings.environment,
                    "mock_mode": resolved_settings.mock_mode,
                    "auth_mode": resolved_settings.auth_mode,
                }
            },
        )
        yield
        logger.info("Backend shutting down")

    application = FastAPI(
        title=resolved_settings.app_name,
        version=resolved_settings.app_version,
        lifespan=lifespan,
    )
    application.state.settings = resolved_settings
    application.state.gateways = resolved_gateways
    application.state.repository = resolved_repository
    application.state.event_repository = resolved_events
    application.state.rate_limiter = resolved_limiter
    application.state.session_manager = session_manager

    application.add_middleware(
        RequestContextMiddleware,
        max_body_bytes=resolved_settings.max_request_body_bytes,
    )
    register_exception_handlers(application)
    application.include_router(router)
    return application


app = create_app()
