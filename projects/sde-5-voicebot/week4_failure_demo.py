from audio.buffer import BoundedAudioBuffer
from audio.device import MockAudioDevice, PermissionState
from audio.lifecycle import AudioLifecycle
from audio.recovery import AudioDeviceRecovery
from audio.schemas import AudioChunk, AudioFormat


def main():
    print("=" * 55)
    print("SDE-5 VOICEBOT - WEEK 4 DEVICE FAILURE DEMO")
    print("=" * 55)

    # 1. Start with an available mock microphone.
    device = MockAudioDevice(
        devices=["Mock Microphone"],
        permission_state=PermissionState.GRANTED,
    )

    buffer = BoundedAudioBuffer(capacity=5)

    lifecycle = AudioLifecycle(
        device=device,
        device_name="Mock Microphone",
        buffer=buffer,
    )

    lifecycle.start()

    print("\n[1] INITIAL CAPTURE")
    print("Device:", device.selected_device)
    print("Capture state:", lifecycle.capture_state)

    # 2. Put one audio chunk into the buffer.
    audio_format = AudioFormat(
        sample_rate=16000,
        channels=1,
        sample_width=2,
    )

    chunk = AudioChunk(
        data=b"\x00\x00" * 160,
        timestamp=0.01,
        sequence_id=0,
        audio_format=audio_format,
    )

    buffer.add(chunk)

    print("\n[2] AUDIO BUFFER")
    print("Buffered chunks:", len(buffer))

    # 3. Create the recovery controller.
    recovery = AudioDeviceRecovery(
        device=device,
        device_name="Mock Microphone",
        buffer=buffer,
        max_retries=3,
        lifecycle=lifecycle,
    )

    # 4. Simulate microphone disconnection.
    print("\n[3] SIMULATING DEVICE DISCONNECTION")
    device.devices = []

    recovery.detect_device_loss()
    print("Recovery state:", recovery.state.value)

    # 5. Attempt reconnection.
    print("\n[4] RECOVERY ATTEMPTS")
    recovered = recovery.recover()

    print("Recovery successful:", recovered)
    print("Attempts made:", recovery.recovery_attempts)
    print("Final recovery state:", recovery.state.value)

    # 6. Verify cleanup.
    print("\n[5] RESOURCE CLEANUP")
    print("Capture state:", lifecycle.capture_state)
    print("Is capturing:", lifecycle.is_capturing)
    print("Remaining buffered chunks:", len(buffer))

    assert recovered is False
    assert recovery.recovery_attempts == 3
    assert lifecycle.capture_state == "stopped"
    assert lifecycle.is_capturing is False
    assert buffer.is_empty

    print("\nFAILURE RECOVERY DEMO PASSED")
    print("=" * 55)


if __name__ == "__main__":
    main()
