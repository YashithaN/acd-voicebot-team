"""Tests for the synthetic-only opt-in capture adapter."""

import pytest

from context_reasoning.capture_adapter import (
    CaptureConfig,
    CaptureError,
    MockVisionAdapter,
    OptInCaptureAdapter,
)


def make_adapter(**config_values):
    return OptInCaptureAdapter(
        MockVisionAdapter("Synthetic Submit button"),
        CaptureConfig(**config_values),
    )


def test_capture_processing_is_disabled_by_default():
    adapter = OptInCaptureAdapter(MockVisionAdapter())

    with pytest.raises(CaptureError, match="disabled"):
        adapter.process_frame(b"synthetic", "frame-001", 0.0)


def test_enabled_processing_still_requires_explicit_opt_in():
    adapter = make_adapter(enabled=True)

    with pytest.raises(CaptureError, match="opt-in"):
        adapter.process_frame(b"synthetic", "frame-001", 0.0)


def test_sampling_interval_limits_processed_frames():
    adapter = make_adapter(enabled=True, sample_interval_seconds=2.0)
    adapter.opt_in()

    first = adapter.process_frame(b"synthetic", "frame-001", 0.0)
    skipped = adapter.process_frame(b"synthetic", "frame-002", 1.5)
    second = adapter.process_frame(b"synthetic", "frame-003", 2.0)

    assert first is not None
    assert skipped is None
    assert second is not None
    assert first.capture_enabled is False
    assert second.frame_id == "frame-003"


def test_decreasing_timestamp_is_rejected_without_changing_sample_boundary():
    adapter = make_adapter(enabled=True, sample_interval_seconds=2.0)
    adapter.opt_in()

    first = adapter.process_frame(b"synthetic", "frame-001", 2.0)

    with pytest.raises(CaptureError, match="less than the last sampled timestamp"):
        adapter.process_frame(b"synthetic", "frame-002", 1.0)

    skipped = adapter.process_frame(b"synthetic", "frame-003", 3.5)
    second = adapter.process_frame(b"synthetic", "frame-004", 4.0)

    assert first is not None
    assert skipped is None
    assert second is not None


def test_frame_size_limit_is_enforced():
    adapter = make_adapter(enabled=True, max_frame_bytes=4)
    adapter.opt_in()

    with pytest.raises(CaptureError, match="size limit"):
        adapter.process_frame(b"12345", "frame-001", 0.0)


def test_mock_vision_returns_synthetic_context_without_real_capture():
    adapter = make_adapter(enabled=True)
    adapter.opt_in()

    context = adapter.process_frame(b"synthetic frame bytes", "frame-001", 0.0)

    assert context is not None
    assert context.capture_enabled is False
    assert context.items[0].content == "Synthetic Submit button"
    assert context.items[0].source.source_type == "synthetic_frame"
    assert context.items[0].source.trust_level == "untrusted"


def test_capture_redacts_recognized_text():
    adapter = make_adapter(
        enabled=True,
    )
    adapter.vision_adapter = MockVisionAdapter(
        "Contact person@example.org about token=secret-value"
    )
    adapter.opt_in()

    context = adapter.process_frame(b"synthetic", "frame-001", 0.0)

    assert context is not None
    assert context.items[0].content == (
        "Contact [REDACTED] about token=[REDACTED]"
    )
    assert context.items[0].item_id == "frame-001-item-001"


def test_opt_out_requires_new_opt_in():
    adapter = make_adapter(enabled=True)
    adapter.opt_in()
    adapter.opt_out()

    with pytest.raises(CaptureError, match="opt-in"):
        adapter.process_frame(b"synthetic", "frame-001", 0.0)


def test_duplicate_frame_id_is_rejected_within_consent_session():
    adapter = make_adapter(enabled=True)
    adapter.opt_in()

    first = adapter.process_frame(b"synthetic", "frame-001", 0.0)

    with pytest.raises(CaptureError, match="Duplicate frame ID"):
        adapter.process_frame(b"synthetic", "frame-001", 2.0)

    assert first is not None


def test_stale_frame_is_rejected():
    adapter = make_adapter(
        enabled=True,
        sample_interval_seconds=1.0,
        max_frame_age_seconds=5.0,
    )
    adapter.opt_in()

    adapter.process_frame(b"synthetic", "frame-001", 10.0)

    with pytest.raises(CaptureError, match="stale"):
        adapter.process_frame(b"synthetic", "frame-002", 4.0)


def test_stale_check_uses_latest_mock_frame_time():
    adapter = make_adapter(
        enabled=True,
        sample_interval_seconds=10.0,
        max_frame_age_seconds=5.0,
    )
    adapter.opt_in()

    adapter.process_frame(b"synthetic", "frame-001", 10.0)
    assert adapter.process_frame(b"synthetic", "frame-002", 12.0) is None

    with pytest.raises(CaptureError, match="latest frame timestamp"):
        adapter.process_frame(b"synthetic", "frame-003", 6.0)


def test_opt_out_resets_sampling_and_frame_tracking():
    adapter = make_adapter(enabled=True, sample_interval_seconds=2.0)
    adapter.opt_in()

    first = adapter.process_frame(b"synthetic", "frame-001", 10.0)
    adapter.opt_out()
    adapter.opt_in()
    restarted = adapter.process_frame(b"synthetic", "frame-001", 0.0)

    assert first is not None
    assert restarted is not None


def test_re_opt_in_starts_a_fresh_session():
    adapter = make_adapter(enabled=True)
    adapter.opt_in()
    adapter.process_frame(b"synthetic", "frame-001", 10.0)
    adapter.opt_out()
    adapter.opt_in()

    reaccepted = adapter.process_frame(b"synthetic", "frame-001", 10.0)

    assert reaccepted is not None