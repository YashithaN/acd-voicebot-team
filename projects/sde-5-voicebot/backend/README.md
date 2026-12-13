# W5 Backend & Sessions (`projects/sde-5-voicebot/backend/`)

## Overview

FastAPI backend for Workstream 5 (Backend & Sessions), running in deterministic **mock mode** by default with in-memory session and event storage, module gateways, local authorization, rate limiting, and zero external credentials.

## Structure

- `main.py` — `create_app()` FastAPI factory and ASGI `app`
- `__main__.py` — Single-command mock-mode launcher (`python -m backend`)
- `routes.py` — Health (`/health`, `/ready`), session lifecycle (`/sessions/*`), event streaming/replay, and mock pipeline (`/sessions/{session_id}/process`)
- `session_models.py` — `SessionState`, `LEGAL_TRANSITIONS`, `SessionRecord`, `CreateSessionRequest`, `SessionResponse`
- `sessions.py` — `SessionManager` enforcing lifecycle transitions, idempotency, expiry, events, and gateway orchestration
- `events.py` — `SessionEvent`, `SessionEventType`, `InMemoryEventRepository`, bounded retention, and SSE/cursor replay
- `repository.py` — `SessionRepositoryProtocol` and `InMemorySessionRepository`
- `gateways.py` — Module gateways (`audio`, `transcription`, `reasoning`, `workflow`) and `GatewayRegistry`
- `security.py` — Local development authorization boundary (`auth_mode`) and `InMemoryRateLimiter`
- `config.py` — `AppSettings` and `load_settings()` with fail-closed validation
- `middleware.py` — `RequestContextMiddleware` (`X-Request-ID`, `X-Correlation-ID`, `max_request_body_bytes`)
- `logging_utils.py` — Structured JSON logging with contextvar propagation & redaction
- `errors.py` — Standardized `ErrorEnvelope` compatible with W6 `SafeError`

---

## Session Lifecycle & Transition Table

Exact lifecycle states: `created`, `active`, `paused`, `stopping`, `completed`, `failed`, `expired`.

| Current State | Permitted Next States | Terminal? |
|---|---|---|
| `created` | `active`, `stopping`, `failed`, `expired` | No |
| `active` | `paused`, `stopping`, `failed`, `expired` | No |
| `paused` | `active`, `stopping`, `failed`, `expired` | No |
| `stopping` | `completed`, `failed` | No |
| `completed` | *(none)* | Yes |
| `failed` | *(none)* | Yes |
| `expired` | *(none)* | Yes |

- Direct transitions to `completed` from `created`, `active`, or `paused` are forbidden (`stopping -> completed` is required).
- Illegal transitions return HTTP `409` with `ErrorEnvelope` (`code="INVALID_INPUT"`, `retryable=False`).

---

## Event System, Replay & Reconnect

Every session maintains an independent, thread-safe, monotonically sequenced (`1, 2, 3, ...`) history of `SessionEvent` records (`event_id`, `session_id`, `sequence_id`, `event_type`, `timestamp`, `correlation_id`, `payload`).

- **SSE Stream:** `GET /sessions/{session_id}/events` (`text/event-stream`)
  - Supports `Last-Event-ID` header or `?after_sequence=<int>` query cursor.
  - Supports `?follow=true|false` and `?max_events=<int>` for bounded replay or snapshot reads.
- **JSON Replay:** `GET /sessions/{session_id}/events/history`
  - Accepts `Last-Event-ID` or `?after_sequence=<int>` and returns `EventReplayResponse`.
- **No Missing or Duplicate Events:** `subscribe_with_replay()` atomically captures missed events and registers a live subscriber queue under the stream lock, deduplicating any live event whose `sequence_id` was already replayed.
- **Expired History Detection:** Bounded by `event_retention_max_per_session` (default `500`) and `event_retention_ttl_seconds` (default `1800`). Requesting `after_sequence` older than retained history returns HTTP `410` (`ErrorEnvelope` with `details_redacted.reason = "event_history_expired"`).

Example PowerShell SSE / replay calls:

```powershell
# Replay missed events after sequence 2
Invoke-RestMethod -Method Get -Uri "http://127.0.0.1:8000/sessions/$id/events/history?after_sequence=2"

# Read SSE replay snapshot with Last-Event-ID
Invoke-WebRequest -Method Get -Uri "http://127.0.0.1:8000/sessions/$id/events?follow=false" -Headers @{ "Last-Event-ID" = "2" }
```

---

## Module Gateways & Mock vs Real Integration Status

`GET /ready` aggregates health across all modules and distinguishes:

- `mock_components`: Active mock implementations (`audio` via W1 `MockAudioDevice`/`MockVAD`/`BoundedAudioBuffer`, `transcription` via W2 `FakeTranscriber`/`SpeechToTextOrchestrator`, `session_repository`).
- `connected_components`: Production-connected modules (`[]` in default mock mode).
- `awaiting_connection`: Unmerged team modules (`reasoning` for W3 `context_reasoning`, `workflow` for W4 `workflow`). Both provide deterministic mock fallbacks (`integration_mode="mock_fallback"`) for `POST /sessions/{session_id}/process` without claiming real modules are connected.
- `unavailable_components`: Components reporting `unavailable` (causes `GET /ready` to return HTTP `503` `not_ready`).

End-to-end mock pipeline example (`POST /sessions/{session_id}/process`):

```powershell
$pcm = [Convert]::ToBase64String([byte[]](1,0,2,0,3,0,4,0))
$body = @{ chunk_id = "chunk-001"; sequence_id = 0; audio_base64 = $pcm } | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/sessions/$id/process" -ContentType "application/json" -Body $body
```

---

## Authorization, Rate Limits & Payload Limits

- **Authorization Boundary:**
  - Public probes: `GET /health`, `GET /ready`.
  - Protected routes: `/sessions`, `/sessions/{id}/*`, `/sessions/{id}/events*`.
  - `VOICEBOT_AUTH_MODE=mock_open` (default): defaults missing `Authorization` to local principal `local-dev`, enforces session `owner_id` isolation (`403 PERMISSION_DENIED`), and rejects malformed `Authorization` headers (`401 PERMISSION_DENIED`).
  - `VOICEBOT_AUTH_MODE=bearer_token` (with `VOICEBOT_LOCAL_AUTH_TOKEN`): requires `Authorization: Bearer <token>` on all protected routes (`401 PERMISSION_DENIED` otherwise).
- **Rate Limiting:** Sliding-window `InMemoryRateLimiter` (`VOICEBOT_RATE_LIMIT_ENABLED=true`, `VOICEBOT_RATE_LIMIT_CREATE_PER_MIN=60`, `VOICEBOT_RATE_LIMIT_LIFECYCLE_PER_MIN=120`) returns HTTP `429` (`code="PROVIDER_ERROR"`, `retryable=True`, `Retry-After` header).
- **Size & Validation Limits:**
  - `VOICEBOT_MAX_REQUEST_BODY_BYTES=65536` → HTTP `413 INVALID_INPUT`.
  - `VOICEBOT_MAX_EVENT_PAYLOAD_BYTES=16384` → HTTP `413 INVALID_INPUT`.
  - Malformed JSON / extra fields → HTTP `422 INVALID_INPUT`.
- **Redaction:** Structured JSON logs propagate `request_id` and `correlation_id` while redacting tokens, credentials, `audio_base64`, `audio_data`, `transcript`, `text`, and PII.

---

## Install, Launch & Test (PowerShell)

From `projects/sde-5-voicebot/`:

```powershell
# Install backend dependencies
..\..\.venv\Scripts\python.exe -m pip install -r requirements.txt

# Launch in mock mode (single command)
..\..\.venv\Scripts\python.exe -m backend

# Run complete test suite
..\..\.venv\Scripts\python.exe -m pytest -v
```
