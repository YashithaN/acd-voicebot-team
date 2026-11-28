
from enum import Enum

from audio.buffer import BoundedAudioBuffer
from audio.device import AudioDevice, DeviceError
from audio.lifecycle import (
    AudioLifecycle,
    AudioState,
    LifecycleError,
)


class RecoveryError(RuntimeError):
    """Raised when audio device recovery fails."""


class RecoveryState(Enum):
    CONNECTED = "connected"
    DISCONNECTED = "disconnected"
    RECOVERING = "recovering"
    CANCELLED = "cancelled"
    FAILED = "failed"


class AudioDeviceRecovery:
    """
    Handles audio-device loss, reconnection and cancellation.

    Each new disconnection receives a fresh retry budget.
    Permanent recovery failure and cancellation release
    buffered audio and stop active capture.
    """

    def __init__(
        self,
        device: AudioDevice,
        device_name: str,
        buffer: BoundedAudioBuffer,
        max_retries: int = 3,
        lifecycle: AudioLifecycle = None,
    ):
        if not isinstance(device, AudioDevice):
            raise RecoveryError("A valid audio device is required.")

        if not isinstance(device_name, str) or not device_name.strip():
            raise RecoveryError("Device name cannot be empty.")

        if not isinstance(buffer, BoundedAudioBuffer):
            raise RecoveryError("A valid audio buffer is required.")

        if (
            isinstance(max_retries, bool)
            or not isinstance(max_retries, int)
            or max_retries < 1
        ):
            raise RecoveryError(
                "Maximum retries must be a positive integer."
            )

        if lifecycle is not None and not isinstance(
            lifecycle, AudioLifecycle
        ):
            raise RecoveryError("A valid audio lifecycle is required.")

        self.device = device
        self.device_name = device_name
        self.buffer = buffer
        self.max_retries = max_retries
        self.lifecycle = lifecycle

        self.state = RecoveryState.CONNECTED
        self.recovery_attempts = 0

    def _release_audio_resources(self):
        """
        Stop active capture and clear audio buffers.

        Temporary recovery attempts do not call this method.
        """
        if self.lifecycle is not None:
            if self.lifecycle.state in (
                AudioState.RUNNING,
                AudioState.PAUSED,
            ):
                try:
                    self.lifecycle.stop()
                except LifecycleError:
                    # Continue cleanup even if lifecycle state changed.
                    pass

            lifecycle_buffer = self.lifecycle.buffer

            if lifecycle_buffer is not self.buffer:
                lifecycle_buffer.clear()

        self.buffer.clear()

    def detect_device_loss(self):
        """Mark a new device-loss incident."""

        if self.state == RecoveryState.CANCELLED:
            raise RecoveryError("Capture has been cancelled.")

        if self.state != RecoveryState.CONNECTED:
            raise RecoveryError("Device is not currently connected.")

        # Every new incident receives a fresh retry budget.
        self.recovery_attempts = 0

        self.state = RecoveryState.DISCONNECTED
        return self.state

    def recover(self):
        """Attempt to reconnect to the selected audio device."""

        if self.state == RecoveryState.CANCELLED:
            raise RecoveryError("Cannot recover after cancellation.")

        if self.state != RecoveryState.DISCONNECTED:
            raise RecoveryError(
                "Device must be disconnected before recovery."
            )

        self.state = RecoveryState.RECOVERING

        while self.recovery_attempts < self.max_retries:
            self.recovery_attempts += 1

            try:
                available_devices = self.device.list_devices()

                if self.device_name not in available_devices:
                    raise DeviceError(
                        "Selected device is unavailable."
                    )

                self.device.select_device(self.device_name)
                self.device.request_permission()

                self.state = RecoveryState.CONNECTED
                return True

            except DeviceError:
                # Preserve buffered audio while retrying.
                continue

        # All retries exhausted: release resources.
        self.state = RecoveryState.FAILED
        self._release_audio_resources()

        return False

    def cancel(self):
        """Stop capture and release buffered audio."""

        if self.state == RecoveryState.CANCELLED:
            return self.state

        self._release_audio_resources()

        self.state = RecoveryState.CANCELLED
        return self.state