import argparse
import hashlib
import json
import platform
import statistics
import time

from datetime import datetime, timezone
from pathlib import Path

from speech_to_text.fake_transcriber import FakeTranscriber


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_FIXTURE = (
    PROJECT_ROOT / "fixtures" / "synthetic_audio" / "sample_audio.pcm"
)


def percentile(values, percent):
    ordered = sorted(values)
    index = max(0, int((percent / 100) * len(ordered) + 0.999999) - 1)
    return ordered[index]


def run_benchmark(fixture_path, iterations=30, warmups=5):
    if iterations <= 0 or warmups < 0:
        raise ValueError("Iterations must be positive and warmups non-negative")

    fixture_path = Path(fixture_path)
    audio_data = fixture_path.read_bytes()

    if not audio_data:
        raise ValueError("Audio fixture cannot be empty")

    provider = FakeTranscriber()

    audio_chunk = {
        "chunk_id": "benchmark",
        "session_id": "benchmark-session",
        "sequence_number": 0,
        "start_ms": 0,
        "end_ms": 2000,
        "audio_data": audio_data,
    }

    for _ in range(warmups):
        provider.transcribe(audio_chunk)

    timings = []

    for index in range(iterations):
        audio_chunk["chunk_id"] = f"benchmark-{index}"

        start = time.perf_counter()
        events = provider.transcribe(audio_chunk)
        elapsed_ms = (time.perf_counter() - start) * 1000

        if not events:
            raise RuntimeError("Provider returned no transcript events")

        timings.append(elapsed_ms)

    return {
        "benchmark_type": "mock_provider_latency",
        "provider": "FakeTranscriber",
        "fixture": fixture_path.name,
        "fixture_size_bytes": len(audio_data),
        "fixture_sha256": hashlib.sha256(audio_data).hexdigest(),
        "iterations": iterations,
        "warmup_iterations": warmups,
        "environment": {
            "python_version": platform.python_version(),
            "platform": platform.platform(),
        },
        "latency_ms": {
            "minimum": round(min(timings), 4),
            "maximum": round(max(timings), 4),
            "average": round(statistics.mean(timings), 4),
            "median": round(statistics.median(timings), 4),
            "p95": round(percentile(timings, 95), 4),
        },
        "recorded_at": datetime.now(timezone.utc).isoformat(),
    }


def main():
    parser = argparse.ArgumentParser(
        description="Benchmark mock speech-to-text provider latency."
    )
    parser.add_argument("--iterations", type=int, default=30)
    parser.add_argument("--warmups", type=int, default=5)
    parser.add_argument(
        "--fixture",
        type=Path,
        default=DEFAULT_FIXTURE,
    )
    args = parser.parse_args()

    report = run_benchmark(
        args.fixture,
        iterations=args.iterations,
        warmups=args.warmups,
    )

    output_path = PROJECT_ROOT / "benchmarks" / "results" / "latency_benchmark.json"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(report, indent=4), encoding="utf-8")

    print(json.dumps(report, indent=4))
    print(f"\nBenchmark report saved to: {output_path}")


if __name__ == "__main__":
    main()
