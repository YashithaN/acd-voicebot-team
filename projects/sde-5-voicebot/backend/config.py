"""Configuration loading and validation for the W5 backend foundation."""

from __future__ import annotations

import os
from typing import Literal, Mapping

from pydantic import BaseModel, ConfigDict, Field, ValidationError


class ConfigurationError(ValueError):
    """Raised when backend startup configuration is invalid or unsafe."""


class AppSettings(BaseModel):
    """Validated runtime settings with safe mock-mode defaults."""

    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)

    app_name: str = Field(default="SDE-5 Voicebot Backend", min_length=1, max_length=100)
    app_version: str = Field(default="0.1.0", min_length=1, max_length=32)
    environment: Literal["development", "test", "staging", "production"] = "development"
    mock_mode: bool = True
    host: str = Field(default="127.0.0.1", min_length=1, max_length=128)
    port: int = Field(default=8000, ge=1, le=65535)
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    max_audio_buffer_chunks: int = Field(default=100, ge=1, le=10000)
    session_ttl_seconds: int = Field(default=1800, ge=10, le=86400)


def _parse_bool(raw: str, key: str) -> bool:
    normalized = raw.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    raise ConfigurationError(f"Invalid boolean configuration for {key}.")


def _parse_int(raw: str, key: str) -> int:
    try:
        return int(raw.strip())
    except ValueError as exc:
        raise ConfigurationError(f"Invalid integer configuration for {key}.") from exc


def load_settings(env: Mapping[str, str] | None = None) -> AppSettings:
    """Load and validate AppSettings from environment variables without requiring secrets."""
    source = os.environ if env is None else env
    raw_values: dict[str, object] = {}

    if "VOICEBOT_APP_NAME" in source:
        raw_values["app_name"] = source["VOICEBOT_APP_NAME"]
    if "VOICEBOT_ENV" in source:
        raw_values["environment"] = source["VOICEBOT_ENV"].strip().lower()
    if "VOICEBOT_MOCK_MODE" in source:
        raw_values["mock_mode"] = _parse_bool(
            source["VOICEBOT_MOCK_MODE"], "VOICEBOT_MOCK_MODE"
        )
    if "VOICEBOT_HOST" in source:
        raw_values["host"] = source["VOICEBOT_HOST"]
    if "VOICEBOT_PORT" in source:
        raw_values["port"] = _parse_int(source["VOICEBOT_PORT"], "VOICEBOT_PORT")
    if "VOICEBOT_LOG_LEVEL" in source:
        raw_values["log_level"] = source["VOICEBOT_LOG_LEVEL"].strip().upper()
    if "VOICEBOT_MAX_AUDIO_BUFFER_CHUNKS" in source:
        raw_values["max_audio_buffer_chunks"] = _parse_int(
            source["VOICEBOT_MAX_AUDIO_BUFFER_CHUNKS"],
            "VOICEBOT_MAX_AUDIO_BUFFER_CHUNKS",
        )
    if "VOICEBOT_SESSION_TTL_SECONDS" in source:
        raw_values["session_ttl_seconds"] = _parse_int(
            source["VOICEBOT_SESSION_TTL_SECONDS"],
            "VOICEBOT_SESSION_TTL_SECONDS",
        )

    try:
        settings = AppSettings(**raw_values)
    except ValidationError as exc:
        bad_fields = sorted(
            ".".join(str(part) for part in err.get("loc", ())) or "settings"
            for err in exc.errors()
        )
        raise ConfigurationError(
            f"Invalid backend configuration for fields: {', '.join(bad_fields)}."
        ) from exc

    if not settings.mock_mode:
        raise ConfigurationError(
            "Live provider mode is not supported in the W5 foundation; VOICEBOT_MOCK_MODE must be true."
        )

    return settings
