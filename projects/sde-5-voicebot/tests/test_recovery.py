
import pytest

from audio.buffer import BoundedAudioBuffer
from audio.device import MockAudioDevice, PermissionState, DeviceError
from audio.lifecycle import AudioLifecycle, AudioState
from audio.recovery import (
    AudioDeviceRecovery,
    RecoveryError,
    RecoveryState,
)
from audio.schemas import AudioChunk, AudioFormat


def make_stress_chunk(sequence_id, audio_format):
    return AudioChunk(
        data=b"\x00\x00" * 160,
        timestamp=sequence_id * 0.01,
        sequence_id=sequence_id,
        audio_format=audio_format,
    )


def make_recovery(
    devices=None,
    permission=PermissionState.GRANTED,
    max_retries=3,
):
    device = MockAudioDevice(
        devices=devices if devices is not None else ["Mock Microphone"],
        permission_state=permission,
    )

    buffer = BoundedAudioBuffer(capacity=5)

    recovery = AudioDeviceRecovery(
        device=device,
        device_name="Mock Microphone",
        buffer=buffer,
        max_retries=max_retries,
    )

    return recovery, device, buffer


def test_device_loss_changes_state():
    recovery, _, _ = make_recovery()

    assert recovery.detect_device_loss() == RecoveryState.DISCONNECTED


def test_successful_reconnection():
    recovery, device, _ = make_recovery()

    recovery.detect_device_loss()

    assert recovery.recover() is True
    assert recovery.state == RecoveryState.CONNECTED
    assert device.selected_device == "Mock Microphone"


def test_recovery_attempt_counter():
    recovery, _, _ = make_recovery()

    recovery.detect_device_loss()
    recovery.recover()

    assert recovery.recovery_attempts == 1


def test_missing_device_causes_recovery_failure():
    recovery, _, _ = make_recovery(devices=[])

    recovery.detect_device_loss()

    assert recovery.recover() is False
    assert recovery.state == RecoveryState.FAILED


def test_recovery_stops_after_max_retries():
    recovery, _, _ = make_recovery(devices=[], max_retries=2)

    recovery.detect_device_loss()
    recovery.recover()

    assert recovery.recovery_attempts == 2


def test_denied_permission_causes_recovery_failure():
    recovery, _, _ = make_recovery(
        permission=PermissionState.DENIED
    )

    recovery.detect_device_loss()

    assert recovery.recover() is False
    assert recovery.state == RecoveryState.FAILED


def test_cancel_clears_buffer():
    recovery, _, buffer = make_recovery()

    audio_format = AudioFormat(
        sample_rate=16000,
        channels=1,
        sample_width=2,
    )

    assert buffer.add(make_stress_chunk(0, audio_format))
    assert buffer.add(make_stress_chunk(1, audio_format))
    assert len(buffer) == 2

    recovery.cancel()

    assert buffer.is_empty
    assert recovery.state == RecoveryState.CANCELLED


def test_cancel_prevents_recovery():
    recovery, _, _ = make_recovery()

    recovery.detect_device_loss()
    recovery.cancel()

    with pytest.raises(RecoveryError):
        recovery.recover()


def test_cancel_is_idempotent():
    recovery, _, _ = make_recovery()

    recovery.cancel()
    result = recovery.cancel()

    assert result == RecoveryState.CANCELLED


def test_cannot_detect_loss_twice():
    recovery, _, _ = make_recovery()

    recovery.detect_device_loss()

    with pytest.raises(RecoveryError):
        recovery.detect_device_loss()


def test_cancel_stops_running_audio_lifecycle():
    device = MockAudioDevice(devices=["Mock Microphone"])
    buffer = BoundedAudioBuffer(capacity=5)

    lifecycle = AudioLifecycle(
        device=device,
        device_name="Mock Microphone",
        buffer=buffer,
    )

    lifecycle.start()

    audio_format = AudioFormat(
        sample_rate=16000,
        channels=1,
        sample_width=2,
    )
    buffer.add(make_stress_chunk(0, audio_format))

    recovery = AudioDeviceRecovery(
        device=device,
        device_name="Mock Microphone",
        buffer=buffer,
        lifecycle=lifecycle,
    )

    recovery.cancel()

    assert lifecycle.state == AudioState.STOPPED
    assert buffer.is_empty
    assert recovery.state == RecoveryState.CANCELLED


def test_cancel_stops_paused_audio_lifecycle():
    device = MockAudioDevice(devices=["Mock Microphone"])
    buffer = BoundedAudioBuffer(capacity=5)

    lifecycle = AudioLifecycle(
        device=device,
        device_name="Mock Microphone",
        buffer=buffer,
    )

    lifecycle.start()
    lifecycle.pause()

    recovery = AudioDeviceRecovery(
        device=device,
        device_name="Mock Microphone",
        buffer=buffer,
        lifecycle=lifecycle,
    )

    recovery.cancel()

    assert lifecycle.state == AudioState.STOPPED
    assert recovery.state == RecoveryState.CANCELLED


def test_recovery_succeeds_after_temporary_device_failure(monkeypatch):
    recovery, device, _ = make_recovery()

    original_select = device.select_device
    calls = {"count": 0}

    def temporary_failure(device_name):
        calls["count"] += 1

        if calls["count"] == 1:
            raise DeviceError("Temporary device failure.")

        return original_select(device_name)

    monkeypatch.setattr(device, "select_device", temporary_failure)

    recovery.detect_device_loss()

    assert recovery.recover() is True
    assert recovery.state == RecoveryState.CONNECTED
    assert recovery.recovery_attempts == 2
    assert calls["count"] == 2


def test_recovery_retries_after_device_discovery_failure(monkeypatch):
    recovery, device, _ = make_recovery()

    original_list = device.list_devices
    calls = {"count": 0}

    def temporary_failure():
        calls["count"] += 1

        if calls["count"] == 1:
            raise DeviceError("Temporary discovery failure.")

        return original_list()

    monkeypatch.setattr(device, "list_devices", temporary_failure)

    recovery.detect_device_loss()

    assert recovery.recover() is True
    assert recovery.recovery_attempts == 2
    assert recovery.state == RecoveryState.CONNECTED


def test_repeated_disconnects_receive_fresh_retry_budget(monkeypatch):
    recovery, device, _ = make_recovery(max_retries=2)

    original_select = device.select_device
    calls = {"count": 0}

    def fail_once_per_incident(device_name):
        calls["count"] += 1

        if calls["count"] in (1, 3):
            raise DeviceError("Temporary device failure.")

        return original_select(device_name)

    monkeypatch.setattr(device, "select_device", fail_once_per_incident)

    # First disconnection: one failure followed by success.
    recovery.detect_device_loss()

    assert recovery.recover() is True
    assert recovery.recovery_attempts == 2

    # Second disconnection must receive a fresh retry budget.
    recovery.detect_device_loss()

    assert recovery.recovery_attempts == 0
    assert recovery.recover() is True
    assert recovery.recovery_attempts == 2

    assert recovery.state == RecoveryState.CONNECTED
    assert calls["count"] == 4


def test_permanent_device_failure_clears_buffer_and_stops_capture(
    monkeypatch,
):
    device = MockAudioDevice(devices=["Mock Microphone"])
    buffer = BoundedAudioBuffer(capacity=5)

    lifecycle = AudioLifecycle(
        device=device,
        device_name="Mock Microphone",
        buffer=buffer,
    )

    lifecycle.start()

    audio_format = AudioFormat(
        sample_rate=16000,
        channels=1,
        sample_width=2,
    )

    assert buffer.add(make_stress_chunk(0, audio_format))
    assert len(buffer) == 1

    # Simulate permanent device unavailability.
    monkeypatch.setattr(device, "list_devices", lambda: [])

    recovery = AudioDeviceRecovery(
        device=device,
        device_name="Mock Microphone",
        buffer=buffer,
        max_retries=3,
        lifecycle=lifecycle,
    )

    recovery.detect_device_loss()

    assert recovery.recover() is False

    assert recovery.state == RecoveryState.FAILED
    assert recovery.recovery_attempts == 3
    assert buffer.is_empty
    assert lifecycle.state == AudioState.STOPPED
    assert lifecycle.is_capturing is False
