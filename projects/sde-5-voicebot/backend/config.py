"""Configuration loading and validation for the W5 backend."""

from __future__ import annotations

import os
from typing import Literal, Mapping

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator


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

    # Event retention & payload limits (Batch 3 + 4)
    event_retention_max_per_session: int = Field(default=500, ge=1, le=50000)
    event_retention_ttl_seconds: int = Field(default=1800, ge=1, le=86400)
    max_request_body_bytes: int = Field(default=65536, ge=256, le=10_485_760)
    max_event_payload_bytes: int = Field(default=16384, ge=128, le=1_048_576)

    # Local authorization & rate limiting (Batch 3 + 4)
    auth_mode: Literal["mock_open", "bearer_token"] = "mock_open"
    local_auth_token: str | None = Field(default=None, repr=False)
    rate_limit_enabled: bool = True
    rate_limit_create_per_minute: int = Field(default=60, ge=1, le=10000)
    rate_limit_lifecycle_per_minute: int = Field(default=120, ge=1, le=10000)

    @model_validator(mode="after")
    def validate_auth_config(self) -> AppSettings:
        if self.auth_mode == "bearer_token":
            if not self.local_auth_token or not self.local_auth_token.strip():
                raise ValueError(
                    "local_auth_token is required when auth_mode is 'bearer_token'."
                )
        return self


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

    str_keys = {
        "VOICEBOT_APP_NAME": "app_name",
        "VOICEBOT_HOST": "host",
        "VOICEBOT_LOCAL_AUTH_TOKEN": "local_auth_token",
    }
    for env_key, field_name in str_keys.items():
        if env_key in source:
            raw_values[field_name] = source[env_key]

    if "VOICEBOT_ENV" in source:
        raw_values["environment"] = source["VOICEBOT_ENV"].strip().lower()
    if "VOICEBOT_LOG_LEVEL" in source:
        raw_values["log_level"] = source["VOICEBOT_LOG_LEVEL"].strip().upper()
    if "VOICEBOT_AUTH_MODE" in source:
        raw_values["auth_mode"] = source["VOICEBOT_AUTH_MODE"].strip().lower()

    bool_keys = {
        "VOICEBOT_MOCK_MODE": "mock_mode",
        "VOICEBOT_RATE_LIMIT_ENABLED": "rate_limit_enabled",
    }
    for env_key, field_name in bool_keys.items():
        if env_key in source:
            raw_values[field_name] = _parse_bool(source[env_key], env_key)

    int_keys = {
        "VOICEBOT_PORT": "port",
        "VOICEBOT_MAX_AUDIO_BUFFER_CHUNKS": "max_audio_buffer_chunks",
        "VOICEBOT_SESSION_TTL_SECONDS": "session_ttl_seconds",
        "VOICEBOT_EVENT_RETENTION_MAX": "event_retention_max_per_session",
        "VOICEBOT_EVENT_RETENTION_TTL_SECONDS": "event_retention_ttl_seconds",
        "VOICEBOT_MAX_REQUEST_BODY_BYTES": "max_request_body_bytes",
        "VOICEBOT_MAX_EVENT_PAYLOAD_BYTES": "max_event_payload_bytes",
        "VOICEBOT_RATE_LIMIT_CREATE_PER_MIN": "rate_limit_create_per_minute",
        "VOICEBOT_RATE_LIMIT_LIFECYCLE_PER_MIN": "rate_limit_lifecycle_per_minute",
    }
    for env_key, field_name in int_keys.items():
        if env_key in source:
            raw_values[field_name] = _parse_int(source[env_key], env_key)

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
            "Live provider mode is not supported in W5 mock mode; VOICEBOT_MOCK_MODE must be true."
        )

    return settings
