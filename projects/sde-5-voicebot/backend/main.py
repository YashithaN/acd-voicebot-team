"""FastAPI application factory and ASGI entry point for W5."""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import AsyncIterator, Callable

from fastapi import FastAPI

from backend.config import AppSettings, load_settings
from backend.errors import register_exception_handlers
from backend.gateways import GatewayRegistry
from backend.logging_utils import configure_logging
from backend.middleware import RequestContextMiddleware
from backend.repository import InMemorySessionRepository
from backend.routes import router
from backend.session_models import Clock, SessionRecord
from backend.sessions import SessionManager


def create_app(
    settings: AppSettings | None = None,
    gateways: GatewayRegistry | None = None,
    repository: InMemorySessionRepository | None = None,
    clock: Clock | None = None,
    on_stop_cleanup: Callable[[SessionRecord], None] | None = None,
) -> FastAPI:
    """Create and configure the W5 FastAPI application in mock mode by default."""
    resolved_settings = settings if settings is not None else load_settings()
    logger = configure_logging(resolved_settings.log_level)

    resolved_gateways = gateways or GatewayRegistry(
        buffer_capacity=resolved_settings.max_audio_buffer_chunks
    )
    resolved_repository = repository or InMemorySessionRepository()
    session_manager = SessionManager(
        settings=resolved_settings,
        repository=resolved_repository,
        gateways=resolved_gateways,
        clock=clock,
        on_stop_cleanup=on_stop_cleanup,
    )

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        logger.info(
            "Backend starting",
            extra={
                "extra_data": {
                    "environment": resolved_settings.environment,
                    "mock_mode": resolved_settings.mock_mode,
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
    application.state.session_manager = session_manager

    application.add_middleware(RequestContextMiddleware)
    register_exception_handlers(application)
    application.include_router(router)
    return application


app = create_app()
