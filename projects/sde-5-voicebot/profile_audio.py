
import math
import statistics
import time
import tracemalloc

from audio.pipeline import AudioEventPipeline
from audio.schemas import AudioChunk, AudioFormat
from audio.vad import MockVAD


# ==========================================
# CONFIGURATION
# ==========================================

TOTAL_CHUNKS = 10_000
WARMUP_CHUNKS = 1_000
REPEAT_RUNS = 5

SAMPLE_RATE = 16_000
CHANNELS = 1
SAMPLE_WIDTH = 2
CHUNK_DURATION_MS = 10
SESSION_ID = "profiling-session"
CORRELATION_ID = "profiling-run"


# ==========================================
# AUDIO SETUP
# ==========================================

def create_audio_format():
    """Create the audio format used during profiling."""
    return AudioFormat(
        sample_rate=SAMPLE_RATE,
        channels=CHANNELS,
        sample_width=SAMPLE_WIDTH,
    )


def create_chunks(total_chunks, audio_format):
    """
    Pre-create synthetic audio chunks.

    Chunk creation happens before profiling so that
    input generation does not affect pipeline timings.
    """
    audio_data = b"\x00\x00" * 160

    return [
        AudioChunk(
            data=audio_data,
            timestamp=sequence_id * CHUNK_DURATION_MS / 1000,
            sequence_id=sequence_id,
            audio_format=audio_format,
        )
        for sequence_id in range(total_chunks)
    ]


def create_pipeline():
    """Create a fresh audio event pipeline."""
    vad = MockVAD(
        threshold=0.5,
        min_speech_duration_ms=100,
    )

    return AudioEventPipeline(
        vad=vad,
        session_id=SESSION_ID,
        correlation_id=CORRELATION_ID,
    )


# ==========================================
# WARM-UP
# ==========================================

def warm_up(audio_format):
    """
    Run an initial workload to reduce first-run effects
    such as interpreter and code-path initialization.
    """
    warmup_chunks = create_chunks(WARMUP_CHUNKS, audio_format)
    pipeline = create_pipeline()

    for chunk in warmup_chunks:
        pipeline.process_chunk(
            chunk=chunk,
            audio_level=0.8,
            duration_ms=CHUNK_DURATION_MS,
        )

    pipeline.finish()

    print(f"Warm-up completed: {WARMUP_CHUNKS} chunks")


# ==========================================
# THROUGHPUT PROFILING
# ==========================================

def measure_throughput(chunks):
    """
    Measure bulk pipeline processing time.

    Chunk construction and pipeline initialization are
    excluded from the timed section.
    """
    pipeline = create_pipeline()

    start_time = time.perf_counter()

    for chunk in chunks:
        pipeline.process_chunk(
            chunk=chunk,
            audio_level=0.8,
            duration_ms=CHUNK_DURATION_MS,
        )

    elapsed_time = time.perf_counter() - start_time

    pipeline.finish()

    throughput = len(chunks) / elapsed_time

    return elapsed_time, throughput, len(pipeline.events)


# ==========================================
# LATENCY PROFILING
# ==========================================

def measure_latency(chunks):
    """
    Measure individual process_chunk call latency.

    This pass does not run tracemalloc, keeping memory
    profiling separate from latency measurements.
    """
    pipeline = create_pipeline()
    latencies_ms = []

    for chunk in chunks:
        start_time = time.perf_counter_ns()

        pipeline.process_chunk(
            chunk=chunk,
            audio_level=0.8,
            duration_ms=CHUNK_DURATION_MS,
        )

        end_time = time.perf_counter_ns()

        latency_ms = (end_time - start_time) / 1_000_000
        latencies_ms.append(latency_ms)

    pipeline.finish()

    return latencies_ms


# ==========================================
# MEMORY PROFILING
# ==========================================

def measure_memory(chunks):
    """
    Measure incremental Python memory allocations.

    Input chunks and pipeline initialization are created
    before tracing starts, so the measurements focus on
    allocations made while processing the audio pipeline.
    """
    pipeline = create_pipeline()

    tracemalloc.start()

    try:
        for chunk in chunks:
            pipeline.process_chunk(
                chunk=chunk,
                audio_level=0.8,
                duration_ms=CHUNK_DURATION_MS,
            )

        pipeline.finish()

        current_memory, peak_memory = tracemalloc.get_traced_memory()

    finally:
        tracemalloc.stop()

    return current_memory, peak_memory, len(pipeline.events)


# ==========================================
# STATISTICS
# ==========================================

def percentile(values, percentile_value):
    """Calculate a nearest-rank percentile."""
    if not values:
        raise ValueError("Cannot calculate percentile of empty data.")

    sorted_values = sorted(values)

    index = max(
        0,
        math.ceil(percentile_value * len(sorted_values)) - 1,
    )

    return sorted_values[index]


def print_report(
    chunks,
    throughput_results,
    all_latencies,
    memory_results,
):
    """Display the complete profiling report."""

    processing_times = [
        result[0] for result in throughput_results
    ]

    throughput_values = [
        result[1] for result in throughput_results
    ]

    generated_events = throughput_results[-1][2]

    current_memory, peak_memory, memory_events = memory_results

    print("\n========== AUDIO PROFILING REPORT ==========")

    print("\n--- Workload ---")
    print(f"Total chunks processed       : {len(chunks)}")
    print(f"Warm-up chunks               : {WARMUP_CHUNKS}")
    print(f"Independent profiling runs   : {REPEAT_RUNS}")
    print(f"Total latency samples        : {len(all_latencies)}")

    print("\n--- Processing Time ---")
    print(
        f"Median processing time       : "
        f"{statistics.median(processing_times):.6f} seconds"
    )

    print(
        f"Minimum processing time      : "
        f"{min(processing_times):.6f} seconds"
    )

    print(
        f"Maximum processing time      : "
        f"{max(processing_times):.6f} seconds"
    )

    print("\n--- Chunk Latency ---")
    print(
        f"Average latency              : "
        f"{statistics.mean(all_latencies):.6f} ms"
    )

    print(
        f"Median latency               : "
        f"{statistics.median(all_latencies):.6f} ms"
    )

    print(
        f"P95 latency                  : "
        f"{percentile(all_latencies, 0.95):.6f} ms"
    )

    print(
        f"Maximum latency              : "
        f"{max(all_latencies):.6f} ms"
    )

    print("\n--- Throughput ---")
    print(
        f"Median throughput            : "
        f"{statistics.median(throughput_values):.2f} chunks/sec"
    )

    print(
        f"Minimum throughput           : "
        f"{min(throughput_values):.2f} chunks/sec"
    )

    print(
        f"Maximum throughput           : "
        f"{max(throughput_values):.2f} chunks/sec"
    )

    print("\n--- Memory ---")
    print(
        f"Current traced memory        : "
        f"{current_memory / 1024:.2f} KB"
    )

    print(
        f"Peak traced memory           : "
        f"{peak_memory / 1024:.2f} KB"
    )

    print(f"Events generated             : {generated_events}")
    print(f"Events in memory pass        : {memory_events}")

    print("\n============================================")
    print("Profiling completed successfully.")


# ==========================================
# MAIN PROFILING FUNCTION
# ==========================================

def run_profile(
    total_chunks=TOTAL_CHUNKS,
    repeat_runs=REPEAT_RUNS,
):
    """Execute independent latency, throughput and memory tests."""

    if not isinstance(total_chunks, int) or isinstance(total_chunks, bool) or total_chunks <= 0:
        raise ValueError("total_chunks must be a positive integer.")

    if not isinstance(repeat_runs, int) or isinstance(repeat_runs, bool) or repeat_runs <= 0:
        raise ValueError("repeat_runs must be a positive integer.")

    print("\nStarting audio pipeline profiling...")

    audio_format = create_audio_format()

    # Pre-create audio inputs outside the timed sections.
    chunks = create_chunks(total_chunks, audio_format)

    # Warm-up before collecting measurements.
    warm_up(audio_format)

    # Measure throughput independently.
    print("\nMeasuring throughput...")

    throughput_results = []

    for run_number in range(repeat_runs):
        elapsed, throughput, events = measure_throughput(chunks)

        throughput_results.append(
            (elapsed, throughput, events)
        )

        print(
            f"Throughput run {run_number + 1}: "
            f"{throughput:.2f} chunks/sec"
        )

    # Measure individual chunk latency independently.
    print("\nMeasuring chunk latency...")

    all_latencies = []

    for run_number in range(repeat_runs):
        latencies = measure_latency(chunks)
        all_latencies.extend(latencies)

        print(
            f"Latency run {run_number + 1}: "
            f"median = {statistics.median(latencies):.6f} ms"
        )

    # Measure memory independently.
    print("\nMeasuring memory usage...")

    memory_results = measure_memory(chunks)

    # Display aggregated results.
    print_report(
        chunks=chunks,
        throughput_results=throughput_results,
        all_latencies=all_latencies,
        memory_results=memory_results,
    )


if __name__ == "__main__":
    run_profile()
