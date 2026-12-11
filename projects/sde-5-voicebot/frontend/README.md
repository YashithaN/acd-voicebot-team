# Academia AI Voice Bot — SDE-5 Frontend (W6)

**Engineer:** Yashitha N  
**Team:** SDE-5  
**Workstream:** W6 — Frontend / UI + User Experience  
**Branch:** `feature/yashitha-w6-frontend`

---

## 1. Architecture

The frontend is an isolated React + TypeScript application inside `projects/sde-5-voicebot/frontend/` that mirrors the existing Python domain contracts in `projects/sde-5-voicebot/audio/` and `projects/sde-5-voicebot/speech_to_text/` without modifying any Python modules.

```text
frontend/
├── e2e/                     # Playwright end-to-end tests
├── public/                  # Static assets (favicon)
├── src/
│   ├── adapters/            # Adapter factory & FutureBackendAdapter boundary
│   ├── app/                 # Application shell & dashboard layout
│   ├── components/          # Reusable UI primitives (Badge, Banner, Empty/Loading)
│   ├── features/
│   │   ├── context/         # Academic grounding sources & opt-in screen context
│   │   ├── demo/            # Deterministic mock simulation toolbar
│   │   ├── privacy/         # Privacy controls & local data clearing
│   │   ├── session/         # Audio device, permissions & lifecycle controls
│   │   ├── transcript/      # Live transcript timeline & error events
│   │   └── workflow/        # Workflow step progress & focus-trapped ApprovalDialog
│   ├── hooks/               # useVoicebotSession & useFocusTrap
│   ├── mocks/               # Deterministic fixtures & MockVoicebotAdapter
│   ├── services/            # VoicebotService (error normalization & safe logging)
│   ├── styles/              # Design tokens & responsive WCAG-compliant CSS
│   ├── types/               # Strict TypeScript contracts (zero `any`)
│   └── utils/               # TranscriptAccumulator, formatters, PII-redacting logger
├── tests/                   # Vitest + React Testing Library unit/integration suites
├── .env.example
├── eslint.config.js
├── index.html
├── package.json
├── playwright.config.ts
├── tsconfig.json
└── vite.config.ts
```

### Contract Alignment with Python Modules

| Python Module | Frontend Counterpart | Behavior Preserved |
|---|---|---|
| `speech_to_text/schemas.py` (`TranscriptSegment`, `TranscriptEvent`) | `src/types/transcript.ts` | Exact fields, `[0, 1]` confidence bounds, `en-IN` default, strict union of `transcript` vs `error` events |
| `speech_to_text/accumulator.py` (`TranscriptAccumulator`) | `src/utils/transcriptAccumulator.ts` | Deduplication by `event_id`, segment updates by `chunk_id`, never downgrades final to interim, sorts by `(sequence_number, start_ms)` |
| `speech_to_text/error_handler.py` & `orchestrator.py` | `src/utils/formatters.ts` & `src/services/voicebotService.ts` | Normalized codes (`TIMEOUT`, `INVALID_INPUT`, `PROVIDER_ERROR`, `INTERNAL_ERROR`), retryability flags, no raw exception leakage |
| `audio/device.py` (`PermissionState`) & `audio/lifecycle.py` (`AudioState`) | `src/types/audio.ts` & `src/mocks/mockAdapter.ts` | `unknown` / `granted` / `denied` permissions and `idle` → `running` ↔ `paused` → `stopped` transitions |

---

## 2. Technology Stack

- **UI:** React 18, TypeScript 5 (`strict: true`, `noImplicitAny: true`)
- **Bundler:** Vite 5
- **Styling:** Modern CSS with design tokens (`src/styles/tokens.css`, `src/styles/global.css`)
- **Unit & Component Testing:** Vitest + React Testing Library + jsdom
- **End-to-End Testing:** Playwright
- **Linting:** ESLint 9 + `typescript-eslint` (`no-explicit-any: error`)

---

## 3. Installation

Run all commands from `projects/sde-5-voicebot/frontend/`:

```bash
cd projects/sde-5-voicebot/frontend
npm install
```

To run Playwright browser tests for the first time, install Chromium:

```bash
npx playwright install chromium
```

---

## 4. Development Server & Mock Mode

Start the local development server:

```bash
npm run dev
```

By default, `VITE_USE_MOCK_ADAPTER` is not set to `'false'`, so the application boots in **Mock Mode**:

- Displays the **Mock Mode Active** banner and header badge.
- Runs locally without a real microphone, API keys, or a backend server.
- Uses deterministic fixtures (`src/mocks/fixtures.ts`) and `MockVoicebotAdapter` (`src/mocks/mockAdapter.ts`).
- Provides a **Mock Simulation Controls** toolbar to trigger interim→final revisions, duplicate event replays, connection drops + reconnects, timeout recovery, approval gates, and offline mode.

---

## 5. Available Features

- **Week 1 (Foundation):** Accessible application shell, dashboard layout, mock-mode banner, session start/stop controls, `unknown`/`granted`/`denied` permission states, fixture-driven transcript timeline, loading/empty/initial states, component tests.
- **Week 2 (Interactive UI):** Pause/resume controls, recording/VAD indicators, offline & error states, interim→final transcript replacement, confidence percentages & tiers, start/end timestamps, context/source panel with explicit screen-context opt-in (**OFF by default**), `aria-live` polite/assertive announcements, keyboard-accessible controls, strict TypeScript without `any`.
- **Week 3 (Backend Boundary & Workflows):** Typed adapter boundary, live stream event subscription, reconnection & replay deduplication without duplicate segments, step-by-step workflow progress, risk-explained Approval/Rejection dialog (rejection never executes the proposed action; Escape/dismiss never silently approves), privacy settings, sanitized errors & PII-redacting logs.
- **Week 4 (Hardening & Finalization):** Focus-trapped modal dialog, responsive desktop/tablet/mobile layouts, deterministic demo scenarios, Vitest integration suite, Playwright E2E suite, troubleshooting guide.

---

## 6. Testing & Verification Commands

```bash
# TypeScript typecheck
npm run typecheck

# ESLint check
npm run lint

# Unit, component & integration tests (Vitest)
npm test

# Production build (runs typecheck + vite build)
npm run build

# End-to-end tests (Playwright)
npm run test:e2e
```

---

## 7. Backend Integration Boundary

The existing Python codebase (`projects/sde-5-voicebot/`) provides local in-process libraries (`AudioLifecycle`, `MockAudioDevice`, `SpeechToTextOrchestrator`) and **does not currently expose HTTP or WebSocket endpoints**.

Consequently:
- `src/adapters/VoicebotAdapter.ts` exports `VoicebotServiceAdapter` and `FutureBackendAdapter`.
- When `VITE_USE_MOCK_ADAPTER=false`, `FutureBackendAdapter` intentionally fails safely with `UNSUPPORTED_BACKEND` instead of calling invented URLs.
- To connect a future backend, implement the methods of `VoicebotServiceAdapter` against documented backend endpoints covering:
  1. `GET /devices` (or browser `MediaDevices` + backend session registration)
  2. `POST /sessions` (start session, returning `VoiceSession`)
  3. `POST /sessions/{id}/pause`, `/resume`, `/stop`
  4. `WS /sessions/{id}/events` streaming `TranscriptEvent` (`transcript` | `error`), `workflow_update`, `approval_requested`, and `connection_state`
  5. `POST /sessions/{id}/approvals/{approvalId}` accepting `{ decision: 'approved' | 'rejected' }` and returning `ApprovalDecisionResult`
  6. `POST /sessions/{id}/retry` for retryable step recovery

---

## 8. Environment Variables

See `.env.example`:

| Variable | Default | Purpose |
|---|---|---|
| `VITE_USE_MOCK_ADAPTER` | `true` (implicit default) | Set to `false` only when integrating a live backend implementing `VoicebotServiceAdapter`. |
| `VITE_API_BASE_URL` | *(unset)* | Base HTTP URL for a future backend adapter. |
| `VITE_WS_URL` | *(unset)* | WebSocket URL for a future live session stream. |

---

## 9. Demonstration Instructions

1. Run `npm run dev` inside `projects/sde-5-voicebot/frontend/` and open the printed local URL.
2. Confirm the **Mock Mode Active** banner is visible and **Screen Context** is **OFF**.
3. Click **Grant Mic Permission**, then **Start Session**.
4. Observe the live transcript timeline streaming interim hypotheses that cleanly upgrade to `Final` segments with confidence scores and timestamps.
5. When the **Action Approval Required** dialog appears, review the **Risk Explanation**:
   - Click **Reject Action** to verify the action is recorded as `Not Executed (Rejected)` and workflow stops safely.
   - Or click **Approve & Execute** to verify explicit execution.
6. Test **Pause**, **Resume**, **Stop**, and the **Mock Simulation Controls** (`Replay Duplicate Event`, `Simulate Timeout`, `Simulate Reconnect + Replay`, `Simulate Offline`).

---

## 10. Troubleshooting

- **Start Session shows `PERMISSION_DENIED`:** Click **Grant Mic Permission** in the Session & Audio Controls panel before starting a session.
- **Screen Context appears disabled:** Screen-context sharing is intentionally **OFF by default** for privacy. Check the explicit opt-in checkbox in the Context or Privacy panel to enable it.
- **`UNSUPPORTED_BACKEND` error appears:** Ensure `VITE_USE_MOCK_ADAPTER` is not set to `false` in `.env` or `.env.local` unless a live backend adapter is configured.
- **Playwright fails with missing browser executable:** Run `npx playwright install chromium` in `projects/sde-5-voicebot/frontend/`.
- **Windows sandbox `EPERM: mkdir` on Node commands:** Retry the command once or run `npm install` with network access outside restricted sandboxes.
