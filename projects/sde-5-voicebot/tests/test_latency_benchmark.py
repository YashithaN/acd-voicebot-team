import hashlib

import pytest

from benchmarks.latency_benchmark import (
    percentile,
    run_benchmark,
)


def test_percentile_calculation():
    assert percentile([1, 2, 3, 4, 5], 95) == 5
    assert percentile([1, 2, 3, 4, 5], 50) == 3


def test_benchmark_returns_required_metrics(tmp_path):
    fixture = tmp_path / "sample.pcm"
    audio_data = b"\x00\x01" * 100
    fixture.write_bytes(audio_data)

    report = run_benchmark(fixture, iterations=5, warmups=1)

    assert report["benchmark_type"] == "mock_provider_latency"
    assert report["provider"] == "FakeTranscriber"
    assert report["iterations"] == 5
    assert report["warmup_iterations"] == 1

    assert report["fixture_sha256"] == hashlib.sha256(
        audio_data
    ).hexdigest()

    assert set(report["latency_ms"]) == {
        "minimum",
        "maximum",
        "average",
        "median",
        "p95",
    }


def test_benchmark_rejects_invalid_iterations(tmp_path):
    fixture = tmp_path / "sample.pcm"
    fixture.write_bytes(b"\x00\x01")

    with pytest.raises(ValueError):
        run_benchmark(fixture, iterations=0)


def test_benchmark_rejects_empty_fixture(tmp_path):
    fixture = tmp_path / "empty.pcm"
    fixture.write_bytes(b"")

    with pytest.raises(ValueError):
        run_benchmark(fixture)


def test_benchmark_rejects_negative_warmups(tmp_path):
    fixture = tmp_path / "sample.pcm"
    fixture.write_bytes(b"\x00\x01")

    with pytest.raises(ValueError):
        run_benchmark(fixture, warmups=-1)
