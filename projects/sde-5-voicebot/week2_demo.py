"""Demonstrate the Week 2 audio pipeline and synthetic-only context/reasoning adapters."""

from audio.buffer import BoundedAudioBuffer
from audio.device import MockAudioDevice, PermissionState
from audio.lifecycle import AudioLifecycle
from audio.mock_source import MockAudioSource
from audio.schemas import AudioFormat
from audio.vad import MockVAD
from context_reasoning.capture_adapter import (
    CaptureConfig,
    MockVisionAdapter,
    OptInCaptureAdapter,
)
from context_reasoning.context_builder import ContextBuildConfig, ContextBuilder
from context_reasoning.llm_adapter import LLMAdapter
from context_reasoning.schemas import ReasoningRequest


def run_audio_demo() -> None:
    """Run the Week 2 mock audio device, buffer, VAD, and lifecycle demo."""
    print("=" * 50)
    print("       SDE-5 VOICEBOT - WEEK 2 DEMO")
    print("=" * 50)

    # 1. Device selection and permission
    print("\n[1] AUDIO DEVICE")
    device = MockAudioDevice(permission_state=PermissionState.GRANTED)
    print("Available devices:", device.list_devices())

    # 2. Initialize bounded buffer and lifecycle
    buffer = BoundedAudioBuffer(capacity=3)
    lifecycle = AudioLifecycle(
        device=device,
        device_name="Mock Microphone",
        buffer=buffer,
    )
    lifecycle.start()
    print("Device selected:", device.selected_device)
    print("Permission:", device.permission_state.value)
    print("Audio state:", lifecycle.state.value)

    # 3. Generate deterministic mock audio
    print("\n[2] MOCK AUDIO STREAM")
    audio_format = AudioFormat(sample_rate=16000, channels=1, sample_width=2)
    audio_data = b"\x01\x00" * 40
    source = MockAudioSource(
        audio_data=audio_data,
        audio_format=audio_format,
        chunk_size=8,
    )
    chunks = list(source.stream())
    print("Generated chunks:", len(chunks))

    # 4. Bounded buffer and backpressure
    print("\n[3] BOUNDED BUFFER")
    for chunk in chunks:
        accepted = buffer.add(chunk)
        print(
            f"Chunk {chunk.sequence_id}:",
            "Accepted" if accepted else "Dropped (buffer full)",
        )
    print("Buffer size:", len(buffer))
    print("Dropped chunks:", buffer.dropped_chunks)

    # 5. Voice Activity Detection
    print("\n[4] VOICE ACTIVITY DETECTION")
    vad = MockVAD(threshold=0.5, min_speech_duration_ms=300)
    speech_detected = vad.process(audio_level=0.8, duration_ms=300)
    print("Speech detected:", speech_detected)

    # 6. Lifecycle controls
    print("\n[5] LIFECYCLE CONTROLS")
    lifecycle.pause()
    print("Paused:", lifecycle.state.value)
    lifecycle.resume()
    print("Resumed:", lifecycle.state.value)
    lifecycle.stop()
    print("Stopped:", lifecycle.state.value)
    print("Buffer after stop:", len(buffer))


def run_context_reasoning_demo() -> None:
    """Run the synthetic-only Week 2 context and reasoning adapter demo."""
    capture = OptInCaptureAdapter(
        MockVisionAdapter("Synthetic screen shows a Submit button"),
        CaptureConfig(enabled=True, sample_interval_seconds=1.0),
    )
    capture.opt_in()

    context = capture.process_frame(
        frame_data=b"synthetic-frame-fixture",
        frame_id="demo-frame-001",
        timestamp=0.0,
    )
    if context is None:
        raise RuntimeError("The first synthetic frame should be sampled.")

    bounded_context = ContextBuilder(
        ContextBuildConfig(max_tokens=200, max_age_seconds=300),
    ).build(
        context,
        question="What button is shown?",
        session=capture.session,
    )

    request = ReasoningRequest(
        request_id="week2-demo-001",
        question="What button is shown?",
        context=bounded_context,
    )
    result = LLMAdapter().complete(request, session=capture.session)

    print("\n[6] WEEK 2 SYNTHETIC CONTEXT DEMO")
    print(f"Capture enabled in ScreenContext: {bounded_context.capture_enabled}")
    print(f"Context items: {len(bounded_context.items)}")
    print(f"Mock answer: {result.answer}")
    print(f"Grounded item IDs: {result.grounded_item_ids}")
    capture.opt_out()


def main() -> None:
    """Run both Week 2 mock audio and synthetic context/reasoning demos."""
    run_audio_demo()
    run_context_reasoning_demo()
    print("\n" + "=" * 50)
    print("          WEEK 2 DEMO COMPLETED")
    print("=" * 50)


if __name__ == "__main__":
    main()
