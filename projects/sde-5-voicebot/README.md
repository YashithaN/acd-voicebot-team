# SDE 5 Voice Bot — Audio Pipeline: Weeks 1, 2, 3 & 4

**Team:** SDE 5
**Engineer:** Yashitha N
**Project:** Academia AI Voice Bot
**Workstream:** W1 – Audio and VAD
**Duration:** Week 1 to Week 4 (Day 1–Day 30)

**Week 1 Branch:** `feature/yashitha`<br>
**Week 2 Branch:** `feature/yashitha-w2-audio-lifecycle`<br>
**Week 3 Branch:** `feature/yashitha-w3-speech-integration`<br>
**Week 4 Branch:** `feature/yashitha-w4-audio-hardening`

---

## 1. Project Overview

This module provides the audio-processing foundation for the Academia AI Voice Bot.

It implements typed audio schemas, deterministic mock audio input, device selection and permissions, audio lifecycle management, Voice Activity Detection (VAD), bounded audio buffering, structured speech-event generation, device-loss recovery, and a mock transcription handoff.

The implementation builds incrementally across four weeks while reusing the shared audio schemas and interfaces. Week 4 focuses on profiling, capture-state visibility, privacy verification, long-session stress testing, device-failure handling, and troubleshooting documentation.

### Week 1 — Audio and VAD Foundation

- Typed audio schemas using immutable dataclasses.
- Deterministic mock audio source.
- Frame-aligned audio chunks.
- Timestamp and sequence ID generation.
- CLI demonstration.
- Unit tests for valid and invalid audio data.

### Week 2 — Device, Lifecycle, VAD and Buffer

- Mock audio device interface.
- Device discovery and selection.
- Permission handling.
- Audio lifecycle management.
- Configurable mock Voice Activity Detection.
- Bounded audio buffer with overflow handling.
- Sequence-gap and late-chunk tracking.
- Week 2 integration demonstration.

### Week 3 — Speech Events, Recovery and Transcription Handoff

- Speech-start and speech-end event generation.
- Normalized typed audio event envelopes.
- Session ID and correlation ID propagation.
- Audio event ordering and sequence validation.
- Device-loss detection and reconnection attempts.
- Cancellation and buffer release.
- Integration with a mock transcription receiver.
- Week 3 end-to-end demonstration.
- Integration and recovery tests.

### Week 4 — Hardening, Profiling and Demonstration Preparation

- Audio-pipeline latency, throughput and Python-traced memory profiling.
- Capture-state properties for idle, running, paused and stopped states.
- Test that mock audio processing creates no files by default in its isolated working directory.
- Long-session buffer and pipeline stress tests.
- Bounded in-memory pipeline event history.
- Repeated-disconnection, retry-budget and permanent-device-failure tests.
- Troubleshooting guide and updated regression evidence.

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
│   ├── buffer.py
│   ├── events.py
│   ├── pipeline.py
│   └── recovery.py
│
├── tests/
│   ├── __init__.py
│   ├── test_audio_privacy.py
│   ├── test_audio_schemas.py
│   ├── test_audio_stress.py
│   ├── test_buffer.py
│   ├── test_device.py
│   ├── test_events.py
│   ├── test_lifecycle.py
│   ├── test_mock_source.py
│   ├── test_pipeline.py
│   ├── test_recovery.py
│   └── test_vad.py
│
├── cli_demo.py
├── week2_demo.py
├── week3_demo.py
├── profile_audio.py
├── PROFILING_REPORT.md
├── TROUBLESHOOTING.md
├── README.md
├── PULL_REQUEST.md
└── .gitignore
```

The project tree above lists the main source, test, demonstration and documentation files used by this workstream. Local environment folders such as `.venv`, `.pytest_cache` and editor settings are not project deliverables.

---

## 3. Technologies and Implementation

- Python
- Dataclasses
- Enum-based state management
- Pytest
- Deterministic mock audio input
- Object-oriented programming
- Event-driven audio processing
- `tracemalloc` for Python allocation profiling

All demonstrations and tests use mock audio data. A physical microphone is not required for the deterministic demonstrations or unit tests.

---

## 4. Quickstart and Commands

Run commands from the `projects/sde-5-voicebot` directory.

### Week 1 CLI Demonstration

```powershell
python .\cli_demo.py
```

### Week 2 Integration Demonstration

```powershell
python .\week2_demo.py
```

The Week 2 demo demonstrates:

1. Mock audio-device discovery.
2. Device selection and permission checking.
3. Deterministic mock audio-stream generation.
4. Bounded-buffer and overflow handling.
5. Voice Activity Detection.
6. Audio pause, resume and stop operations.
7. Buffer clearing after stopping.

### Week 3 Integration Demonstration

```powershell
python .\week3_demo.py
```

The Week 3 demo demonstrates:

1. Creation of a mock audio format.
2. Generation of deterministic audio chunks.
3. Speech activity detection.
4. Speech-start event generation.
5. Audio event generation with session and correlation IDs.
6. Audio-chunk handoff to a mock transcription receiver.
7. Speech-end event generation.
8. Integration summary.

### Week 4 Profiling

```powershell
python .\profile_audio.py
```

### Run the Complete Test Suite

```powershell
python -m pytest -v
```

### Run Individual Test Modules

```powershell
python -m pytest .\tests\test_audio_schemas.py -v
python -m pytest .\tests\test_mock_source.py -v
python -m pytest .\tests\test_device.py -v
python -m pytest .\tests\test_lifecycle.py -v
python -m pytest .\tests\test_vad.py -v
python -m pytest .\tests\test_buffer.py -v
python -m pytest .\tests\test_events.py -v
python -m pytest .\tests\test_pipeline.py -v
python -m pytest .\tests\test_recovery.py -v
python -m pytest .\tests\test_audio_privacy.py -v
python -m pytest .\tests\test_audio_stress.py -v
```

---

## 5. Shared Audio Schemas — Week 1

All shared audio schemas are defined in `audio/schemas.py`.

Existing schemas are reused throughout the implementation. Duplicate audio schema definitions are avoided.

### AudioError

Base exception for invalid audio data and audio-related validation errors.

### AudioFormat

Describes PCM audio characteristics.

- `sample_rate`: Samples per second in Hz.
- `channels`: Number of audio channels.
- `sample_width`: Bytes per sample.
- `frame_size`: Computed from channel count and sample width.

### AudioChunk

Represents an immutable audio chunk.

- `data`: Raw audio bytes.
- `timestamp`: Capture timestamp.
- `sequence_id`: Audio chunk sequence identifier.
- `audio_format`: Associated audio format.

The schemas validate audio formats, timestamps, sequence IDs and frame alignment.

---

## 6. Mock Audio Source — Week 1

Defined in `audio/mock_source.py`.

Features:

- Simulates microphone input without physical hardware.
- Generates deterministic audio chunks.
- Splits data into frame-aligned chunks.
- Assigns monotonically increasing sequence IDs.
- Generates timestamps based on audio offsets.
- Rejects invalid and misaligned source data.

---

## 7. Device Adapter and Permissions — Week 2

Defined in `audio/device.py`.

### AudioDevice

Abstract interface supporting:

- Listing available audio devices.
- Selecting an audio device.
- Requesting microphone permission.

### MockAudioDevice

Provides deterministic device behavior for testing.

### PermissionState

Supported states:

- `UNKNOWN`
- `GRANTED`
- `DENIED`

Unsupported devices and unavailable permissions raise `DeviceError`.

---

## 8. Audio Lifecycle Controller — Week 2

Defined in `audio/lifecycle.py`.

The `AudioLifecycle` controller manages audio-capture states.

### Supported States

- `IDLE`
- `RUNNING`
- `PAUSED`
- `STOPPED`

### Supported Operations

| Operation | Description |
|---|---|
| Start | Selects the configured device and checks permissions |
| Pause | Pauses running audio capture |
| Resume | Resumes paused audio capture |
| Stop | Stops capture and clears buffered audio |

Invalid lifecycle transitions raise `LifecycleError`.

The controller supports injected device adapters and buffers for integration testing.

### Capture-State Indicator

The lifecycle exposes the following properties:

- `is_capturing`: Boolean indicator that is true while the lifecycle is running.
- `capture_state`: String representation of the current lifecycle state, such as `idle`, `running`, `paused` or `stopped`.

These properties allow a caller or frontend to identify the current capture state without reading internal implementation details.

---

## 9. Voice Activity Detection — Week 2

Defined in `audio/vad.py`.

### MockVAD

Provides deterministic voice activity detection using configurable parameters.

- `threshold`: Minimum audio level required to count as speech.
- `min_speech_duration_ms`: Minimum accumulated speech duration required for detection.

### Behavior

- Audio levels above the threshold accumulate speech duration.
- Audio levels below the threshold reset accumulated speech duration.
- Speech is detected after the minimum duration is reached.
- Invalid threshold, audio level or duration values are rejected.

The current implementation is a deterministic mock VAD, not a production speech-recognition model.

---

## 10. Bounded Audio Buffer — Week 2

Defined in `audio/buffer.py`.

The `BoundedAudioBuffer` manages incoming audio chunks within a fixed capacity.

### Features

- Configurable buffer capacity.
- FIFO retrieval of accepted chunks.
- Drop-newest overflow policy.
- Dropped-chunk counter.
- Sequence-gap tracking.
- Late and duplicate chunk detection.
- Buffer-clearing support.

When the buffer reaches capacity, incoming chunks are rejected and the dropped-chunk counter is incremented.

Stopping the lifecycle controller clears the connected buffer.

---

## 11. Speech Events — Week 3

Defined in `audio/events.py`.

The event module provides structured event representations for the audio pipeline.

### SpeechEventType

Supported event types:

- `SPEECH_STARTED`
- `SPEECH_ENDED`
- `AUDIO_CHUNK`

### SpeechEvent

Each event contains:

- `event_type`: Type of event.
- `session_id`: Identifies the active voice session.
- `correlation_id`: Connects related events.
- `timestamp_ms`: Event timestamp in milliseconds.
- `sequence_id`: Audio sequence identifier when applicable.
- `audio_chunk`: Associated audio chunk for audio events.

### Validation

- Session ID cannot be empty.
- Correlation ID cannot be empty.
- Timestamp must be non-negative.
- Audio events require a valid audio chunk.
- Event sequence ID must match the associated audio chunk.
- Speech-boundary events cannot contain audio-chunk data.

---

## 12. Audio Event Pipeline — Week 3 and Week 4

Defined in `audio/pipeline.py`.

The `AudioEventPipeline` converts audio chunks and VAD decisions into structured speech events.

### Main Responsibilities

1. Accepts an audio chunk.
2. Processes the supplied audio level and duration through VAD.
3. Detects the beginning of speech.
4. Emits a speech-start event.
5. Emits audio-chunk events while speech is active.
6. Detects silence and emits a speech-end event.
7. Maintains session and correlation identifiers.
8. Rejects out-of-order audio chunks.
9. Closes an active speech segment when `finish()` is called.

### Event Ordering

The expected event sequence is:

```text
SPEECH_STARTED
       |
       v
  AUDIO_CHUNK
       |
       v
  AUDIO_CHUNK
       |
       v
  AUDIO_CHUNK
       |
       v
  SPEECH_ENDED
```

Sequence gaps are accepted by the pipeline, while out-of-order chunks are rejected.

### Bounded Event History — Week 4

The pipeline retains at most `MAX_RETAINED_EVENTS` events in its in-memory `events` history. The configured limit is 1,000 events. When the limit is exceeded, the oldest retained events are removed and the newest events remain available.

`process_chunk()` continues to return the events generated for that individual chunk. Callers that need to consume every event should process those returned events rather than relying on `pipeline.events` as an unlimited event log. The bounded history prevents the pipeline itself from retaining an ever-growing list of audio events during long sessions.

---

## 13. Device-Loss Recovery — Week 3 and Week 4

Defined in `audio/recovery.py`.

The `AudioDeviceRecovery` component handles audio-device disconnection, reconnection and cancellation.

### RecoveryState

Supported states:

- `CONNECTED`
- `DISCONNECTED`
- `RECOVERING`
- `CANCELLED`
- `FAILED`

### Recovery Operations

| Operation | Description |
|---|---|
| Detect device loss | Marks the device as disconnected and starts a new recovery incident |
| Recover | Attempts to reconnect to the configured device |
| Retry | Repeats reconnection attempts up to the configured maximum |
| Cancel | Stops an attached active or paused lifecycle and clears buffered audio |

### Recovery and Cleanup Behavior

- Each new device-loss incident receives a fresh retry budget.
- Temporary discovery or device-selection failures can be retried.
- Buffered audio is preserved while retry attempts are still in progress.
- When all retries are exhausted, recovery enters `FAILED` and releases the attached audio resources.
- Resource cleanup stops an active or paused lifecycle and clears the associated buffers.
- Cancellation stops an active or paused lifecycle, clears buffered audio, changes the state to `CANCELLED` and prevents subsequent recovery attempts.

The recovery implementation reuses the existing audio device, bounded-buffer and lifecycle interfaces.

---

## 14. Transcription Handoff — Week 3

The Week 3 demonstration includes a `MockTranscriptionReceiver` in `week3_demo.py`.

It receives audio events generated by the audio event pipeline.

### Handoff Process

```text
Mock Audio Source
       |
       v
 Audio Chunks
       |
       v
  Mock VAD
       |
       v
 Audio Event Pipeline
       |
       v
 Structured Speech Events
       |
       v
 Mock Transcription Receiver
```

The receiver collects audio chunks from `AUDIO_CHUNK` events.

This validates the event handoff in mock mode. It is not a live integration with the team's production transcription adapter or a speech-recognition service.

---

## 15. Test Coverage

The project contains tests covering the implementation across all four weeks.

### Week 1

- Audio-format validation.
- Audio-chunk validation.
- Invalid timestamps and sequence IDs.
- Frame alignment.
- Deterministic mock-source generation.

### Week 2

- Device discovery and selection.
- Permission states.
- Lifecycle transitions.
- Capture-state properties.
- VAD threshold and speech duration.
- Buffer capacity and FIFO behavior.
- Overflow and dropped-chunk tracking.
- Sequence gaps, late chunks and duplicate chunks.

### Week 3

- Speech-start and speech-end events.
- Event validation.
- Session and correlation ID propagation.
- Audio-event ordering.
- Silence and false-trigger handling.
- Sequence ordering and gaps.
- Device-loss detection.
- Successful and unsuccessful recovery.
- Recovery retry limits.
- Cancellation and buffer clearing.
- Cancellation of running and paused lifecycles.

### Week 4

- Mock audio pipeline does not create files by default in the isolated test working directory.
- Buffer capacity remains bounded while 10,000 chunks are submitted.
- FIFO ordering is preserved under load.
- Dropped-chunk counters are updated under stress.
- The pipeline processes 10,000 sequential chunks while retaining no more than 1,000 events.
- Repeated device disconnections receive fresh retry budgets.
- Permanent device failure exhausts the configured retries, clears the audio buffer and stops active capture.

---

## 16. Latest Test Results

The complete test suite was executed using:

```powershell
python -m pytest -v
```

Latest verified result after the Week 4 pipeline, privacy, stress and recovery changes:

```text
114 passed, 1 warning in 0.89s
```

All 114 tests passed successfully.

The warning originates from the installed AnyIO pytest plugin and concerns the deprecated `_pytest.python.CallSpec2` alias. It does not indicate a project test failure. The warning is from the local test environment rather than a failing project test.

---

## 17. Demo Evidence

### Week 3 Demo

The Week 3 demonstration was executed using:

```powershell
python .\week3_demo.py
```

Observed results from the recorded Week 3 run:

- Session ID: `demo-session-001`
- Correlation ID: `demo-correlation-001`
- Speech-start event generated.
- Four audio chunks received by the mock transcription receiver.
- Speech-end event generated.
- Total events generated: 6.
- Demo completed successfully.

The demonstration uses deterministic mock audio data and does not require a physical microphone.

### Week 4 Demo Evidence

The Week 4 test suite verifies the normal mock-processing path, bounded long-session processing, temporary device-recovery failures and permanent device failure. Record the final interactive/demo run output and clean-clone setup result here when those release checks have been performed. The automated test results above are not a substitute for recording the final demonstration evidence.

---

## 18. Implementation Notes and Limitations

- Existing Week 1 audio schemas are reused.
- No duplicate shared audio schema definitions are introduced.
- Mock mode is used for deterministic testing.
- No real microphone recordings are included in the test fixtures or intended deliverables.
- No credentials or secrets are required for the mock demonstrations.
- The bounded audio buffer uses a drop-newest overflow policy.
- The VAD is a deterministic mock implementation.
- The transcription receiver is a local mock handoff, not a production transcription integration.
- The privacy test checks that the mock pipeline creates no files under its isolated temporary working directory. It is not a system-wide filesystem monitor.
- Profiling results use synthetic/mock audio and Python-traced memory. They are not real microphone, operating-system process-memory or production latency measurements.
- The pipeline's `events` property retains only the most recent 1,000 events. Consumers requiring complete event delivery should consume the per-call return value from `process_chunk()`.

---

## 19. Current Project Status

**Week 1:** Audio schemas, deterministic mock audio source, CLI demonstration and unit tests completed.

**Week 2:** Device adapter, permission handling, lifecycle controller, mock VAD, bounded audio buffer, integration demonstration and tests completed.

**Week 3:** Speech events, audio event pipeline, device-loss recovery, cancellation, mock transcription handoff, integration demonstration and tests completed.

**Week 4:** Profiling script and report, capture-state properties, privacy test, long-session stress test, bounded pipeline event history, recovery hardening, troubleshooting guide and regression updates implemented.

**Latest automated verification:** 114 tests passed, 1 environment warning.

**Engineer:** Yashitha N
**Team:** SDE 5
**Project:** Academia AI Voice Bot

---

## 20. Week 4 — Profiling and Performance Testing

### Objective

Evaluate audio-pipeline processing latency, throughput and Python-traced memory consumption using a deterministic mock audio environment.

### Profiling Execution

Run the profiling script from the project directory:

```powershell
python .\profile_audio.py
```

The script uses synthetic audio chunks. The recorded profiling configuration uses 10,000 measured chunks, a warm-up phase, repeated throughput and latency runs, and a separate memory measurement using `tracemalloc`.

### Recorded Profiling Results

The following figures are from the recorded profiling run currently documented in `PROFILING_REPORT.md`. Results can vary between runs and should be regenerated after material pipeline changes.

| Metric | Recorded Result |
|---|---:|
| Measured chunks | 10,000 |
| Throughput — median | 404,664.98 chunks/sec |
| Throughput — minimum | 361,237.74 chunks/sec |
| Throughput — maximum | 494,054.06 chunks/sec |
| Processing time — median | 0.024712 seconds |
| Processing time — minimum | 0.020241 seconds |
| Processing time — maximum | 0.027683 seconds |
| Average chunk latency | 0.003175 ms |
| Median chunk latency | 0.003200 ms |
| 95th percentile chunk latency | 0.004300 ms |
| Maximum chunk latency | 0.123100 ms |
| Generated events | 1,000 |
| Events in memory pass | 1,000 |
| Current traced memory | 157.03 KB |
| Peak traced memory | 157.45 KB |

### Observations

- The profiling workload uses synthetic audio chunks rather than a physical microphone.
- Throughput varied across the five recorded runs; the median and observed range are therefore included instead of presenting a single run as a guaranteed rate.
- Latency values describe the measured mock pipeline calls in the recorded run.
- Memory values are Python-traced allocations reported by `tracemalloc`; they are not total process RAM or operating-system memory usage.

**Important:** These results describe the recorded profiling run. These figures were regenerated after the bounded event-history change. Rerun `python .\profile_audio.py` after any further material pipeline changes and refresh `PROFILING_REPORT.md`.

Detailed methodology and the recorded output are documented in `PROFILING_REPORT.md`.

---

## 21. Week 4 — Privacy, Stress and Troubleshooting

### Privacy Verification

The test in `tests/test_audio_privacy.py` verifies that running the mock audio pipeline does not create files by default in an isolated temporary working directory.

Execution:

```powershell
python -m pytest .\tests\test_audio_privacy.py -v
```

Latest full-suite result includes this test as passing. The check is scoped to the test's temporary working directory; it is not a system-wide filesystem monitor.

### Long-Session Stress Testing

Stress tests are defined in `tests/test_audio_stress.py`.

They verify:

- Buffer capacity remains bounded while 10,000 chunks are submitted.
- FIFO ordering is maintained for accepted chunks.
- Dropped-chunk counters are updated correctly.
- The pipeline processes 10,000 chunks with sequential IDs.
- Pipeline event history remains within the configured 1,000-event limit.
- The latest audio event and final speech-end event remain available after the long run.

### Device Failure and Recovery Testing

Recovery tests in `tests/test_recovery.py` verify:

- Temporary device-selection failure followed by successful retry.
- Temporary device-discovery failure followed by successful retry.
- Repeated disconnections receive a fresh retry budget.
- Permanent device unavailability stops after the configured retry limit.
- Permanent recovery failure clears buffered audio and stops an active lifecycle.
- Cancellation clears buffered audio and stops an attached running or paused lifecycle.

### Capture-State Indicator

The audio lifecycle exposes:

- `is_capturing`
- `capture_state`

Tests verify the indicator for idle, running, paused and stopped states.

### Troubleshooting Guide

Device, permission, lifecycle, buffer, recovery, privacy and testing guidance is documented in `TROUBLESHOOTING.md`.

---

## 22. Week 4 — Regression Test Results and Deliverables

The complete project test suite was executed using:

```powershell
python -m pytest -v
```

Latest verified result:

```text
114 passed, 1 warning in 0.89s
```

All 114 tests passed. The warning is the AnyIO/pytest deprecation warning for the `CallSpec2` alias and does not represent a failed project test.

### Week 4 Deliverables

- Audio profiling script (`profile_audio.py`).
- Profiling methodology and recorded results (`PROFILING_REPORT.md`).
- Capture-state properties and lifecycle tests.
- Privacy verification test (`tests/test_audio_privacy.py`).
- Long-session buffer and pipeline stress tests (`tests/test_audio_stress.py`).
- Device-failure, repeated-disconnection and recovery-cleanup tests (`tests/test_recovery.py`).
- Troubleshooting guide (`TROUBLESHOOTING.md`).
- Updated project README and regression evidence.

### Final Release Checks

Before treating the workstream as release-complete, verify and record:

- A clean-clone setup using the documented commands.
- The normal demonstration path.
- The failure demonstration path for device unavailability/recovery.
- The final profiling run after the latest pipeline changes, with the report refreshed if the results differ.
- The full test suite passing on the release candidate.
- The pull request opened against the agreed team integration branch, reviewed and merged.

**Automated regression status:** 114 tests passed, 1 non-blocking environment warning.<br>
**Implementation status:** Week 4 hardening and regression changes are implemented. Final demo, clean-clone and merge evidence should be recorded separately when completed.

### Week 4 Device Failure Demonstration

Run the simulated device failure scenario:

```powershell
python .\week4_failure_demo.py
```

This demonstration verifies:
1. Device-loss detection.
2. Three recovery attempts.
3. Graceful recovery failure.
4. Capture shutdown.
5. Audio-buffer cleanup.

The scenario uses a deterministic mock device and requires no physical microphone.
