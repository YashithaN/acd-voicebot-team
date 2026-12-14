# Academia AI Voice Bot | SDE 5

This release candidate supports a browser mock, a scripted FastAPI demo, microphone capture and a hybrid assistant. See [architecture and team integration gaps](docs/architecture.md) and the [instructor checklist](PULL_REQUEST.md). Weekly notes below describe earlier milestones.

**Full local regression:** 329 passed with synthetic audio and a cached model. Python 285, Vitest 31, Chromium 13 (7 mock/accessibility, 4 capture, 1 hybrid and 1 reminder retrieval). Groq HTTP and speech playback are simulated in automated tests. Physical microphone quality and live Groq require separate checks.

## Setup on Windows

For hybrid mode, install the Python requirements, copy the blank backend template and prime the model before starting Uvicorn. See [Hybrid mode](#hybrid-mode) for the browser flags. The browser mock only requires the frontend. For a clean mock demo, run `npm ci` then `npm run dev` in `frontend` with the default flags.

Use Python 3.13.2 and Node 24 (tested versions). From this project directory in PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
if (!(Test-Path backend\.env)) { Copy-Item backend\.env.example backend\.env }
.\.venv\Scripts\python.exe -m pytest -q
```

From the project root, prime the model cache before first use. This avoids
waiting on a download during a recording. The first command uses the Windows
PowerShell syntax for a project-local Hugging Face cache.

~~~powershell
$env:HF_HOME = "$PWD\.venv\hf"
.\.venv\Scripts\python.exe -c "from dotenv import load_dotenv; load_dotenv('backend/.env'); from speech_to_text.local import WhisperClient; WhisperClient()._load()"
~~~

The weights live under .models/. For offline starts after priming, set
HF_HUB_OFFLINE=1 in the backend environment. The default WHISPER_MODEL=small
is multilingual and runs with WHISPER_DEVICE=cpu and WHISPER_COMPUTE_TYPE=int8.
Python 3.13.2 was tested with PyAV 16.1.0. Use the pinned version for WAV decoding.

Start the backend from the project root after priming. Capture-only mode can skip priming.

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.app:app --env-file backend/.env --host 127.0.0.1 --port 8000 --ws-max-size 1024
```

Keep the server on loopback with a single worker. Sessions are in memory and unauthenticated.
Use a second PowerShell window in this project. The following example starts capture only. For hybrid operation set VITE_ENABLE_HYBRID to true before launching Vite.

```powershell
$env:Path = "$(Resolve-Path .\.venv\Scripts);$env:Path"
Set-Location frontend
npm ci
npx playwright install chromium
$env:VITE_USE_MOCK_ADAPTER='false'
$env:VITE_ENABLE_MICROPHONE='true'
$env:VITE_ENABLE_HYBRID='false'
$env:VITE_API_BASE_URL='http://127.0.0.1:8000'
npm run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

Visit http://127.0.0.1:5173 in a browser with AudioWorklet support. Grant Mic
Permission checks and releases the default input. Start opens the device again,
Pause disables it and flushes speech, Resume continues and Stop releases the input
while the server finishes pending segments. Use a trusted local server.

## Hybrid mode

Set GROQ_API_KEY only in the server process environment or ignored backend/.env.
Leave it blank for local transcription, named reminders and reviewed factual answers. Never use a VITE_ key
for credentials. Restart Uvicorn after changing backend/.env. The default model
is openai/gpt-oss-20b. For requests routed to Groq, only text and up to five previous turns are sent.
No screen or microphone audio is sent to Groq. Clear Transcript clears the UI.
Start a new session to reset the assistant conversation.

Stop the previous Vite process before starting another one. From frontend:

~~~powershell
$env:VITE_USE_MOCK_ADAPTER='false'
$env:VITE_ENABLE_MICROPHONE='true'
$env:VITE_ENABLE_HYBRID='true'
$env:VITE_API_BASE_URL='http://127.0.0.1:8000'
npm run dev -- --host 127.0.0.1 --port 5173 --strictPort
~~~

| Local mock | Microphone | Hybrid | Behavior |
| --- | --- | --- | --- |
| true | any | any | Existing browser mock, no API |
| false | false | any | FastAPI scripted demo |
| false | true | false | PCM capture and frame counts only |
| false | true | true | Local Whisper and optional Groq reasoning |

The audio socket carries 640-byte mono PCM16LE frames every 20 ms. Speech
ends after 600 ms of quiet or 25 seconds. The amplitude gate can miss very
quiet speech. A second model VAD pass filters silence. Stop drains for at
most 90 seconds. Disconnect cancels delivery, but native inference may finish
in its worker. Recognition uses a bounded queue and a single shared model.

Enable Speak replies to use browser voices. Stop speaking interrupts playback.
Speech output temporarily suppresses microphone frames. Voice availability and
whether a selected system voice uses a cloud service depend on the browser.

Ask to create a study reminder for tomorrow at 9 AM. Check the title, local
date, time and UTC offset before approving. Ask to list reminders, then use
the returned numeric ID for updates or deletion. Tasks can omit the due time.
Approvals expire after two minutes. The SQLite file backend/data/voicebot.sqlite3
contains items, proposed values, decisions and execution records in plaintext.
Deletion removes the active item but retains the audit history. Storage alone
does not schedule alarms. Keep this single-user development service on loopback.

## Reminder routing in hybrid mode

Explicit action requests bypass factual lookup. For example, say 'Create a
reminder called AI project review for tomorrow at 10 AM.' The local parser
accepts named reminders and 'remind me to' commands with a title followed by
today, tomorrow or YYYY-MM-DD and a time. India time (UTC+05:30) determines
the local day. Repeat the complete command if the assistant asks for clarification.
Other action formats can use the configured Groq client.

Review the title, date and time in the approval dialog. SQLite records the
pending proposal for auditing, but only an explicit approval before expiry
inserts the reminder. Rejection and expiration leave the reminder list unchanged.

To test the named reminder using an English synthetic voice, run the full
regression commands below. Set NAMED_REMINDER_WAV to the absolute path of
that WAV for pytest and the hybrid Playwright configuration. Unset it to run
the original hybrid browser scenario. Both tests isolate their SQLite files.

## Read saved reminders and tasks

In hybrid mode, say "List my reminders", "Show all my tasks", "What is my
next reminder?", "Do I have any reminders tomorrow?" or "Get reminder number
two". The local read route queries backend/data/voicebot.sqlite3 without
approval, Groq or external evidence lookup. A storage error is reported
separately from a successful query that returned no rows.

Results include each item's ID, title, due time in IST and schedule status.
The existing database has no completion flag. Scheduled and overdue refer
to the due time, while tasks without a deadline are unscheduled. The next
reminder is the soonest one that is still due. Within the same conversation,
ask "What about tomorrow?", "Show me the second one" or "When is it due?".
References use IDs and re-read current data. Creating, editing and deleting
still require approval.

For the two-browser regression, set NAMED_REMINDER_WAV as above. Also set
LIST_REMINDERS_WAV to the absolute path of a 16 kHz mono PCM16 WAV saying
"List my reminders" with one second of leading and trailing silence. Run
the hybrid Playwright command below. The first browser approves creation.
Another browser requests the list using a separate microphone session
and checks the reply against the approved title and time. The test runs
against a temporary database.

## Verified answers in hybrid mode

For questions outside the action route, the backend searches two local, reviewed collections.
It uses the previous tournament topic for short follow-ups, never a previous
assistant answer as evidence. The result and sources travel together on the
assistant_reply event. The browser displays links and speaks only the answer.
This path does not need a Groq key and cannot propose or approve changes.

* context_reasoning/official_results.json holds tournament results by format
  and year. The initial records cover the men's ODI finals in 2003, 2011 and
  2023, India's 2023 group and semifinal results, and the men's 2024 T20 final.
  A bare World Cup question defaults to men's ODI cricket and the answer names
  the competition. Specify T20 when appropriate.
* context_reasoning/official_facts.json holds subject, attribute, value and
  source records for individual lookups. The initial records cover the 2023
  player of the tournament and the 2024 T20 final date.
* Both are offline snapshots. To add coverage, verify each value against the
  linked official article, add the record, test ambiguous and unsupported
  questions, and restart the backend. Source hosts are explicitly allowlisted
  in context_reasoning/grounding.py. Duplicate or invalid records cause the
  affected lookup to abstain. No runtime web search sends audio or queries
  to publishers.

Unsupported factual requests receive an explicit verification message.
The intent checks are conservative and may miss unusual phrasing. Groq
handles other conversation and action requests. Run the offline regressions
with python -m pytest tests/test_grounding.py -q.

## Full regression on Windows

Use Windows PowerShell with System.Speech and an English voice. Install dependencies and Chromium as above, prime Whisper, then open a fresh shell at the project root. These commands create three synthetic inputs in the ignored virtual environment. Without the two recognition WAV variables, three Python cases skip. The hybrid Playwright configuration selects its directory based on NAMED_REMINDER_WAV, so run it twice.

~~~powershell
$env:Path = "$(Resolve-Path .\.venv\Scripts);$env:Path"
$env:HF_HUB_OFFLINE='1'
Add-Type -AssemblyName System.Speech
function Write-VoicebotFixture([string]$File, [string]$Words) {
  $voice = New-Object System.Speech.Synthesis.SpeechSynthesizer
  try {
    $format = [System.Speech.AudioFormat.SpeechAudioFormatInfo]::new(16000,16,1)
    $voice.SetOutputToWaveFile($File,$format)
    $prompt = New-Object System.Speech.Synthesis.PromptBuilder
    $prompt.AppendBreak([TimeSpan]::FromSeconds(1))
    $prompt.AppendText($Words)
    $prompt.AppendBreak([TimeSpan]::FromSeconds(1))
    $voice.Speak($prompt)
  } finally { $voice.Dispose() }
}
$env:WHISPER_TEST_WAV="$PWD\.venv\study-test.wav"
$named="$PWD\.venv\named-test.wav"
$env:LIST_REMINDERS_WAV="$PWD\.venv\listing-test.wav"
Write-VoicebotFixture $env:WHISPER_TEST_WAV "Please create a study reminder for tomorrow morning at nine o'clock."
Write-VoicebotFixture $named "Create a reminder called AI project review for tomorrow at 10 AM."
Write-VoicebotFixture $env:LIST_REMINDERS_WAV "List my reminders."
$env:NAMED_REMINDER_WAV=$named
python -m pip check
python -m pytest -q
Set-Location frontend
$env:VITE_USE_MOCK_ADAPTER='true'
$env:VITE_ENABLE_MICROPHONE='false'
$env:VITE_ENABLE_HYBRID='false'
npm run typecheck
npm run lint
npm test -- --pool=threads --maxWorkers=1 --minWorkers=1
npm run build
npm run test:e2e -- --workers=1
npx playwright test -c playwright.capture.config.ts --workers=1 --output=test-results/capture
$env:NAMED_REMINDER_WAV=$null
npx playwright test -c playwright.hybrid.config.ts --workers=1 --timeout=210000 --output=test-results/hybrid
$env:NAMED_REMINDER_WAV=$named
npx playwright test -c playwright.hybrid.config.ts --workers=1 --timeout=210000 --output=test-results/named
$env:VITE_USE_MOCK_ADAPTER='false'
$env:VITE_ENABLE_MICROPHONE='true'
$env:VITE_ENABLE_HYBRID='true'
npm run build
~~~

Reserve port 4173 for the mock suite and ports 5189/8189 for capture and 5190/8190 for hybrid. The hybrid runs use real local recognition, temporary databases, intercepted Groq HTTP and a speech synthesis spy. Timing and recognition can vary by installed voice.

## Historical weekly documentation

The sections below describe the original audio and mock milestones. Use the release instructions above for current setup and test counts.

---

# SDE 5 Voice Bot — Audio Pipeline: W1 & W2

**Team:** SDE 5
**Engineer:** Yashitha N
**Workstream:** W1 – Audio and VAD
**Duration:** Week 1 and Week 2 (Day 1 – Day 14)
**Week 1 Branch:** `feature/yashitha`
**Week 2 Branch:** `feature/yashitha-w2-audio-lifecycle`

---

## 1. Overview

This module provides the foundation of the Academia AI Voice Bot audio pipeline.

It implements typed audio schemas, deterministic mock audio input, device selection and permissions, audio lifecycle management, Voice Activity Detection (VAD), and bounded audio buffering.

### Week 1 — Audio and VAD Foundation

- **Typed Audio Schemas:** Immutable dataclass contracts (`AudioFormat`, `AudioChunk`, and `AudioError`) with strict input validation.
- **Deterministic Mock Audio Source:** A fake microphone source emitting frame-aligned chunks with continuous timestamps and monotonically increasing sequence IDs.
- **CLI Demo:** A terminal stream demo printing chunk metadata.
- **Unit Test Suite:** Validation of valid inputs, invalid parameters, empty chunks, and corrupt or unaligned audio chunks.

### Week 2 — Device, Lifecycle, VAD and Buffer

- **Device Adapter:** Mock audio device interface supporting device listing, device selection, and permission states.
- **Permission Handling:** Handles granted, denied, and unknown microphone permission states.
- **Audio Lifecycle Controller:** Supports start, pause, resume, and stop operations while rejecting invalid transitions.
- **Voice Activity Detection:** Configurable mock VAD with speech threshold and minimum speech duration.
- **Bounded Audio Buffer:** Capacity-limited buffer with overflow handling, dropped-chunk counters, sequence-gap tracking, and late-chunk detection.
- **Integration Demo:** Demonstrates the audio pipeline using mock data without requiring a physical microphone.

---

## 2. Project Structure

```text
sde-5-voicebot/
│
├── audio/
│   ├── __init__.py
│   ├── schemas.py
│   ├── mock_source.py
│   ├── device.py
│   ├── lifecycle.py
│   ├── vad.py
│   └── buffer.py
│
├── tests/
│   ├── __init__.py
│   ├── test_audio_schemas.py
│   ├── test_mock_source.py
│   ├── test_device.py
│   ├── test_lifecycle.py
│   ├── test_vad.py
│   └── test_buffer.py
│
├── cli_demo.py
├── week2_demo.py
├── README.md
├── PULL_REQUEST.md
└── .gitignore
```

---

## 3. Quickstart & Commands

Run all commands from the `projects/sde-5-voicebot` directory unless otherwise specified.

### Run Week 1 CLI Demonstration

```bash
python cli_demo.py
```

### Run Week 2 Integration Demonstration

```bash
python week2_demo.py
```

The Week 2 demo demonstrates:

1. Mock audio device discovery.
2. Device selection and permission checking.
3. Deterministic mock audio stream generation.
4. Bounded buffer and overflow handling.
5. Voice Activity Detection.
6. Audio pause, resume, and stop operations.
7. Buffer clearing after stopping.

### Run the original unittest suite

```bash
python -m pytest -v
```

### Run Individual Test Modules

```bash
python -m pytest tests/test_audio_schemas.py -v
python -m pytest tests/test_mock_source.py -v
python -m pytest tests/test_device.py -v
python -m pytest tests/test_lifecycle.py -v
python -m pytest tests/test_vad.py -v
python -m pytest tests/test_buffer.py -v
```

---

## 4. Schema Specifications & Contracts

All shared audio schemas are defined once in `audio/schemas.py`.

### AudioError(ValueError)

Base exception raised for invalid audio data, parameters, corrupt chunks, or misaligned audio frames.

### AudioFormat

Describes PCM audio characteristics.

- `sample_rate` (`int`): Samples per second in Hz. Must be greater than zero.
- `channels` (`int`): Audio channel count.
- `sample_width` (`int`, default `2`): Byte depth per sample.
- `frame_size` (`int`, property): Computed as `channels * sample_width`.

### AudioChunk

Represents an immutable chunk of audio streaming through the pipeline.

- `data` (`bytes`): Non-empty raw audio bytes aligned to the audio frame size.
- `timestamp` (`float`): Finite, non-negative capture timestamp.
- `sequence_id` (`int`): Non-negative sequence identifier.
- `audio_format` (`AudioFormat`): Format metadata associated with the chunk.

---

## 5. Mock Audio Source

Defined in `audio/mock_source.py`.

- Simulates live microphone input without physical hardware.
- Splits audio data into frame-aligned chunks deterministically.
- Assigns monotonically increasing sequence IDs.
- Calculates timestamps based on audio offsets.
- Rejects invalid or misaligned source data.

---

## 6. Device Adapter and Permissions — Week 2

Defined in `audio/device.py`.

### AudioDevice

Abstract interface defining:

- Listing available audio devices.
- Selecting an audio device.
- Requesting microphone permission.

### MockAudioDevice

Provides deterministic device behavior for testing without a real microphone.

### PermissionState

Supported permission states:

- `UNKNOWN`
- `GRANTED`
- `DENIED`

Unsupported devices and unavailable permissions raise `DeviceError` rather than crashing the application.

---

## 7. Audio Lifecycle Controller — Week 2

Defined in `audio/lifecycle.py`.

The `AudioLifecycle` controller manages the audio capture lifecycle.

### Supported States

- `IDLE`
- `RUNNING`
- `PAUSED`
- `STOPPED`

### Supported Operations

| Operation | Description |
|---|---|
| Start | Selects the configured device, checks permission, and starts capture |
| Pause | Pauses running audio capture |
| Resume | Resumes paused audio capture |
| Stop | Stops capture and clears buffered data |

Invalid lifecycle transitions raise `LifecycleError`.

The controller can use an injected device adapter and bounded buffer for integration testing.

---

## 8. Voice Activity Detection — Week 2

Defined in `audio/vad.py`.

### MockVAD

Provides deterministic voice activity detection using configurable parameters.

- `threshold`: Minimum audio level required to count as speech.
- `min_speech_duration_ms`: Minimum accumulated speech duration required for detection.

### Behavior

- Audio levels above the configured threshold accumulate speech duration.
- Audio levels below the threshold reset accumulated speech duration.
- Speech is detected once the minimum duration is reached.
- Invalid threshold, audio level, or duration values are rejected.

The current implementation is a deterministic mock VAD, not a production speech-recognition model.

---

## 9. Bounded Audio Buffer — Week 2

Defined in `audio/buffer.py`.

The `BoundedAudioBuffer` manages incoming audio chunks within a fixed capacity.

### Features

- Configurable maximum buffer capacity.
- FIFO retrieval of accepted chunks.
- Overflow handling using a drop-newest policy.
- Dropped-chunk counter.
- Sequence-gap counter.
- Late and duplicate chunk detection.
- Buffer clearing support.

When the buffer reaches capacity, incoming chunks are rejected and the dropped-chunk counter is incremented.

Stopping the lifecycle controller clears the connected buffer.

---

## 10. Test Suite Summary

At Week 2 completion, the project test suite contained **68 passing tests**.

### Test Coverage

- **Audio Schemas:** Valid and invalid formats, timestamps, sequence IDs, and corrupt chunks.
- **Mock Audio Source:** Deterministic chunk generation, frame alignment, timestamps, and sequence ordering.
- **Device Adapter:** Device discovery, selection, unsupported devices, and permission states.
- **Lifecycle Controller:** Start, pause, resume, stop, invalid transitions, permission denial, unsupported devices, and buffer clearing.
- **Voice Activity Detection:** Thresholds, minimum speech duration, silence, noise, and invalid inputs.
- **Bounded Buffer:** Capacity, FIFO retrieval, overflow, dropped chunks, sequence gaps, late chunks, and duplicate chunks.

### Week 2 Test Result (historical)

```text
68 passed, 1 warning
```

The warning is a pytest deprecation warning originating from the installed AnyIO plugin. It does not indicate a test failure.

---

## 11. Week 2 Demo Output

The Week 2 demo uses mock audio data and does not require a physical microphone.

Expected demonstration results:

- Available device: Mock Microphone
- Permission: Granted
- Generated audio chunks: 10
- Buffer capacity: 3
- Accepted chunks: 3
- Dropped chunks: 7
- Speech detection: True
- Lifecycle transitions: Running → Paused → Running → Stopped
- Buffer size after stop: 0

---

## 12. Implementation Notes

- Existing Week 1 schemas are reused; duplicate schema definitions are avoided.
- Mock mode is used for deterministic testing without real microphone hardware.
- No real microphone recordings or credentials are required for the test suite.
- The bounded buffer uses a deterministic drop-newest overflow policy.
- The current VAD implementation is a configurable mock interface.

---

## 13. Week 2 status

**Week 1:** Foundation implementation and tests completed.

**Week 2:** Device adapter, permission handling, lifecycle controller, mock VAD, bounded buffer, integration tests, and demo completed.

**Historical verification:** 68 tests passed successfully.

**Engineer:** Yashitha N
**Team:** SDE 5
**Project:** Academia AI Voice Bot

---

## Week 3 — Speech Events and Shared Transcription Integration

### Implemented Components

- `audio/events.py` — Speech-start, audio-chunk and speech-end events.
- `audio/pipeline.py` — VAD-based speech event generation.
- `audio/recovery.py` — Device-loss detection, recovery and cancellation.
- `speech_to_text/audio_bridge.py` — Connects Week 3 audio events to the shared W2 orchestrator.

### Shared Speech-to-Text Integration

Week 3 reuses the existing W2 components:
- SpeechToTextOrchestrator
- FakeTranscriber
- SpeechToTextAdapter
- Shared transcript schemas and error handling

No duplicate W2 implementations are introduced.

### Week 3 Test Coverage

- Speech event validation.
- Audio event ordering.
- Silence and noise handling.
- Sequence validation.
- Device recovery and cancellation.
- End-to-end transcription integration.

### Demo Verification

Run:

`python week3_demo.py`

Verified results:
- 4 audio chunks forwarded.
- 4 transcript events generated.
- Speech-start and speech-end events generated.
- Final transcript displayed successfully.

### Historical Week 3 results

Week 3 tests: **33 passed**

Complete project suite: **140 passed**

The demo uses deterministic mock audio and the shared W2 FakeTranscriber. It does not claim production speech-recognition service integration.

**Engineer:** Yashitha N
**Team:** SDE 5
**Project:** Academia AI Voice Bot
