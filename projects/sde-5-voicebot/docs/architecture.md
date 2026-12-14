# Hybrid architecture and workstream review

The supported deployment is a single-user loopback service with one Uvicorn worker. Use the [setup guide](../README.md) for flags and the [review checklist](../PULL_REQUEST.md) for acceptance tests.

## From microphone to reply

1. React selects the mock adapter or FastAPI in `frontend/src/adapters/VoicebotAdapter.ts`. The scripted backend demo works without capture. Capture alone reports frame counts. Hybrid mode also enables recognition and replies.
2. `Microphone.ts` acquires a browser stream. `pcm-worklet.js` produces 20 ms frames of mono 16 kHz PCM16LE. FastAPI checks origin, protocol, session state and 640-byte frames at `/sessions/{session_id}/audio`. Pause flushes speech. Stop releases the device and permits a bounded drain. Disconnection cancels delivery, though native inference can finish in the background.
3. `backend/recognition.py` queues segments. `speech_to_text/local.py` keeps 200 ms of pre-roll, ends speech after 600 ms of quiet or 25 seconds, encodes WAV and runs local Faster-Whisper with VAD. The default is multilingual small on CPU with int8. Quiet speech can be missed. The existing provider interface still supports FakeTranscriber.
4. `backend/assistant.py` and `context_reasoning/groq_client.py` route final text. The table below describes the paths. Assistant events carry answers and optional sources to React. `VoiceOutput.tsx` handles opt-in speech, duplicate suppression and cancellation. The browser determines available voices and whether synthesis uses a remote service.

| Request | Owner and result |
| --- | --- |
| Saved items and follow-ups | `item_queries.py` resolves references. The repository re-reads SQLite without approval or Groq. Errors and empty results are distinct. |
| Recognized reminder command | `reminder_intent.py` resolves dates in UTC+05:30. Ambiguous input prompts clarification. Explicit actions bypass evidence lookup. |
| Supported factual question | `grounding.py` consults reviewed JSON snapshots and returns source links. Unverified recognized questions receive an abstention. No live search. |
| Conversation or other proposal | The backend Groq SDK uses structured output and validation. Free text has no execution authority. Intent heuristics have limited coverage. |

## Trust boundaries

- `backend/reminders.py` stores pending proposals before approval. A matching session and proposal ID, explicit approval within 120 seconds and valid parameters are required for mutation. The transaction guards against duplicate decisions and stale changes. A new proposal for repeated wording has its own ID. Stopping capture can leave a pending approval reviewable until expiry.
- SQLite retains plaintext audit data after item deletion. Status derives from due time. No alarms are scheduled. Sessions are in memory and lack user isolation. Keep the service private.
- Audio stays local. Groq can receive the current text and up to five prior turns, including locally parsed action requests. Saved-item reads and their results are excluded from this history. Clearing the visible transcript does not erase server history. Start a new session for a fresh conversation. Screen context examples are synthetic.

## W2-W5 comparison for PR #19

Compared with the following open team revisions. These are integration decisions and remaining checks, not a claim of feature parity.

| Team work | Existing overlap | Remaining integration and acceptance check |
| --- | --- | --- |
| [W2 #14](https://github.com/YashithaN/acd-voicebot-team/pull/14) b5a0a740 | Provider boundary, cancellation, fixture and model tests | Exercise long sessions and redacted logs against the current adapter. Record latency and add regression CI. |
| [W3 #16](https://github.com/YashithaN/acd-voicebot-team/pull/16) ec68898d and [#17](https://github.com/YashithaN/acd-voicebot-team/pull/17) 926c02d1 | Context schemas, validation, mock reasoning and action proposals | Reconcile the two versions of shared tests. Invalidate stale consent, test injection and privacy, add golden evaluations and latency instrumentation. Map workflow handoff to the existing approval gate. |
| [W4 #15](https://github.com/YashithaN/acd-voicebot-team/pull/15) c5d1efea | Approval, expiry, audit and transactional reminder execution | Map registry policies and dependencies to validated proposals. Test checkpoint recovery and replay without a second SQLite write. Keep one execution authority. |
| [W5 #18](https://github.com/YashithaN/acd-voicebot-team/pull/18) 21dd3b00 | Session control, REST, WebSocket events and replay | Align session IDs and event contracts before adopting gateways or SSE. Test idempotent starts, readiness, authentication, rate limits and redaction against both browser sockets. Preserve the audio endpoint. |

The GitHub frontend workflow covers the mock path. Python, capture and hybrid checks currently require local execution.
