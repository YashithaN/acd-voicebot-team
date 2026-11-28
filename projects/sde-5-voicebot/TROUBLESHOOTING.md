# W1 – Audio & VAD Troubleshooting Guide

**Project:** SDE-5 Voicebot
**Workstream:** W1 – Audio & VAD
**Week:** 4

## 1. Overview

This guide describes common audio device, permission, lifecycle, buffer and recovery issues encountered while running the W1 Audio & VAD implementation.

The project currently uses deterministic mock audio components for development and testing.

## 2. Audio Device Not Available

**Possible symptoms:**
- No supported audio devices available.
- Selected device is unavailable.
- Device recovery fails.

**Troubleshooting:**
1. Verify that the requested device name exists in the available device list.
2. Check that the mock device configuration contains the expected device.
3. Verify that the selected device name matches exactly.
4. Run the recovery tests.

Test command:

```powershell
python -m pytest .\tests\test_recovery.py -q
```

## 3. Microphone Permission Issues

**Possible symptoms:**
- Microphone permission denied.
- Microphone permission is not available.
- Device recovery fails.

**Troubleshooting:**
1. Check the configured permission state.
2. Verify that permission is set to `PermissionState.GRANTED` for successful mock capture.
3. Test denied and granted permission scenarios.

The current mock implementation supports:
- UNKNOWN
- GRANTED
- DENIED

## 4. Audio Lifecycle Issues

The audio lifecycle supports the following states:

- IDLE
- RUNNING
- PAUSED
- STOPPED

**Troubleshooting:**
1. Check the current lifecycle state.
2. Verify that the requested operation is valid for that state.
3. Use `is_capturing` to check whether capture is active.
4. Use `capture_state` to retrieve the current state.

Cancellation stops an attached running or paused lifecycle.

Test command:

```powershell
python -m pytest .\tests\test_lifecycle.py -q
```

## 5. Audio Buffer Overflow

**Possible symptoms:**
- Incoming audio chunks are dropped.
- Buffer reaches its configured capacity.

**Troubleshooting:**
1. Check the buffer capacity.
2. Monitor the dropped chunk counter.
3. Verify sequence IDs.
4. Ensure that consumers retrieve chunks at an appropriate rate.

The current bounded buffer uses a drop-newest overflow policy.

Test command:

```powershell
python -m pytest .\tests\test_buffer.py -q
```

## 6. Device Disconnection and Recovery

**Possible symptoms:**
- Device changes to disconnected state.
- Reconnection attempts fail.
- Recovery reaches the FAILED state.

**Troubleshooting:**
1. Detect device loss.
2. Verify that the selected device is available.
3. Check permission state.
4. Review the recovery attempt counter.
5. Check whether the maximum retry limit has been reached.

The recovery component supports:
- Device loss detection.
- Reconnection attempts.
- Maximum retry limits.
- Recovery failure handling.
- Cancellation and buffer cleanup.

Test command:

```powershell
python -m pytest .\tests\test_recovery.py -q
```

## 7. Audio Pipeline Sequence Errors

**Possible symptoms:**
- Audio chunks arrive out of sequence.
- Pipeline raises an invalid sequence error.

**Troubleshooting:**
1. Check the sequence ID of every incoming chunk.
2. Ensure that chunks are processed in increasing sequence order.
3. Check for duplicate or late chunks.
4. Verify that each chunk uses a valid AudioChunk schema.

## 8. Privacy Verification

The mock audio source and pipeline should not create files by default during the tested processing flow.

Run:

```powershell
python -m pytest .\tests\test_audio_privacy.py -q
```

The test uses a temporary working directory to verify that the tested mock pipeline does not create files there.

## 9. Stress Testing

To verify buffer stability under long workloads, run:

```powershell
python -m pytest .\tests\test_audio_stress.py -q
```

The tests check:
- Buffer capacity under 10,000 chunks.
- FIFO ordering.
- Dropped chunk tracking.

## 10. Running the Complete Test Suite

Run all project tests:

```powershell
python -m pytest -q
```

Latest recorded verification:

```text
113 passed, 1 warning in 0.85s
```

The warning is from the installed AnyIO pytest plugin and is unrelated to project test failures.

## 11. Profiling

Run the audio profiling script:

```powershell
python .\profile_audio.py
```

The script measures processing latency, throughput and Python-traced memory usage.

Refer to `PROFILING_REPORT.md` for the recorded profiling results.

## 12. Important Notes

- The current implementation uses mock audio devices.
- A physical microphone is not required for the mock tests.
- The VAD is deterministic and threshold-based.
- Real microphone hardware and production transcription performance have not been benchmarked by these tests.
- Do not commit real microphone recordings, credentials or sensitive audio data.

---

**Document:** W1 Audio & VAD Troubleshooting Guide
**Team:** SDE 5
**Status:** Week 4 documentation
