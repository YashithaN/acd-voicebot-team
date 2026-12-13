# W5 Backend & Sessions (`projects/sde-5-voicebot/backend/`)

## Overview

FastAPI backend for Workstream 5 (Backend & Sessions), running in deterministic **mock mode** by default with in-memory storage, explicit session lifecycle management, and zero external credentials.

## Structure

- `main.py` — `create_app()` FastAPI factory and ASGI `app`
- `__main__.py` — Single-command mock-mode launcher (`python -m backend`)
- `routes.py` — System routes (`/health`, `/ready`) and session lifecycle endpoints (`/sessions/*`)
- `session_models.py` — `SessionState`, `LEGAL_TRANSITIONS`, `SessionRecord`, `CreateSessionRequest`, `SessionResponse`
- `sessions.py` — `SessionManager` enforcing transitions, idempotency, expiry, and per-session locking
- `repository.py` — `SessionRepositoryProtocol` and `InMemorySessionRepository` (copy-isolated, version-checked)
- `config.py` — `AppSettings` and `load_settings()` with fail-closed validation
- `middleware.py` — `RequestContextMiddleware` (`X-Request-ID` & `X-Correlation-ID`)
- `logging_utils.py` — Structured JSON logging with contextvar propagation & redaction
- `errors.py` — Standardized `ErrorEnvelope` compatible with W6 `SafeError` and domain mappers
- `gateways.py` — Module gateway interfaces (`audio`, `transcription`, `reasoning`, `workflow`)

---

## Session Lifecycle Overview

Every session is stored in `InMemorySessionRepository` with timezone-aware UTC timestamps (`created_at`, `updated_at`, `expires_at`), an optimistic concurrency `version` counter, and its originating `correlation_id`.

Exact lifecycle states: `created`, `active`, `paused`, `stopping`, `completed`, `failed`, `expired`.

### State Transition Table

| Current State | Permitted Next States | Terminal? |
|---|---|---|
| `created` | `active`, `stopping`, `failed`, `expired` | No |
| `active` | `paused`, `stopping`, `failed`, `expired` | No |
| `paused` | `active`, `stopping`, `failed`, `expired` | No |
| `stopping` | `completed`, `failed` | No |
| `completed` | *(none)* | Yes |
| `failed` | *(none)* | Yes |
| `expired` | *(none)* | Yes |

- Direct transitions from `created`, `active`, or `paused` to `completed` are **forbidden**; stopping always passes through `stopping -> completed` (or `stopping -> failed` if stop cleanup fails).
- Illegal transitions return HTTP `409` with the standardized `ErrorEnvelope` (`code="INVALID_INPUT"`, `retryable=False`).

---

## API Endpoints & Example Requests

- `GET /health` — Application liveness & mock-mode status
- `GET /ready` — Component readiness (`ready_mock` vs `awaiting_connection`)
- `POST /sessions` — Create a session in `created` state (`201 Created`, or `200 OK` on `Idempotency-Key` replay)
- `GET /sessions/{session_id}` — Fetch current session state (updates to `expired` if TTL elapsed)
- `POST /sessions/{session_id}/start` — `created -> active`
- `POST /sessions/{session_id}/pause` — `active -> paused`
- `POST /sessions/{session_id}/resume` — `paused -> active`
- `POST /sessions/{session_id}/stop` — `created | active | paused -> stopping -> completed`

Example PowerShell requests (assuming the server is running on `http://127.0.0.1:8000`):

```powershell
$headers = @{ "X-Correlation-ID" = "corr-demo-001" }
$session = Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/sessions" -Headers $headers -ContentType "application/json" -Body "{}"
$id = $session.session_id

Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/sessions/$id/start" -Headers $headers
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/sessions/$id/pause" -Headers $headers
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/sessions/$id/resume" -Headers $headers
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/sessions/$id/stop" -Headers $headers
```

---

## Idempotency Behavior

W5 distinguishes **idempotent repetition** (safe retries of the same command when already in the command's target state) from **illegal transitions**:

- `POST /sessions` with an `Idempotency-Key` header returns the existing session (`idempotent_replay: true`) if repeated with matching parameters; reusing the same key with different parameters returns `409 INVALID_INPUT`.
- Repeating `start` on an already `active` session returns the current `active` session without restarting or incrementing `version` (`idempotent_replay: true`).
- Repeating `pause` on an already `paused` session returns the current `paused` session without bumping `version`.
- Repeating `resume` on an already `active` session returns the current `active` session without bumping `version`.
- Repeating `stop` on an already `completed` session returns the `completed` session without running stop cleanup again or bumping `version`.
- Calling `start` on `paused`, `pause` on `created`, `resume` on `created`, or any lifecycle command on `failed`/`expired` is **illegal** and returns `409 INVALID_INPUT`.

---

## Expiry Behavior

- At creation, `expires_at = created_at + timedelta(seconds=session_ttl_seconds)` (default `1800`, configurable via `VOICEBOT_SESSION_TTL_SECONDS` or optional `ttl_seconds` in `POST /sessions`).
- Every `get_session` and lifecycle operation checks `now >= expires_at` atomically inside `InMemorySessionRepository` and `SessionManager` before acting.
- Once expired, non-terminal sessions (`created`, `active`, `paused`) transition to `expired` (`version += 1`) and cannot be started, paused, resumed, or completed.

---

## Install, Launch & Test (PowerShell)

From `projects/sde-5-voicebot/`:

```powershell
# Install backend dependencies
..\..\.venv\Scripts\python.exe -m pip install -r requirements.txt

# Launch in mock mode (single command)
..\..\.venv\Scripts\python.exe -m backend

# Run the complete test suite (W1/W2 + W5 foundation + W5 session lifecycle)
..\..\.venv\Scripts\python.exe -m pytest -v
```
