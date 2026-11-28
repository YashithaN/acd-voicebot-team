# W1 - Audio & VAD: Performance Profiling Report

**Project:** SDE-5 Voicebot
**Workstream:** W1 - Audio & VAD
**Week:** 4
**Profiling Tools:** Python `time`, `statistics`, and `tracemalloc`

## 1. Objective

Evaluate processing latency, throughput, and Python memory consumption of the audio event pipeline under a simulated long-session workload.

## 2. Test Environment

- Python-based mock audio pipeline
- MockVAD for deterministic voice activity detection
- AudioEventPipeline for audio chunk processing
- Sample rate: 16 kHz
- Audio format: Mono, 16-bit
- Chunk duration: 10 ms
- Total chunks per run: 10,000
- Warm-up workload: 1,000 chunks
- Independent throughput runs: 5
- Independent latency runs: 5
- Total latency samples: 50,000

## 3. Profiling Results

### 3.1 Processing Time

| Metric | Result |
|---|---:|
| Median processing time | 0.024712 seconds |
| Minimum processing time | 0.020241 seconds |
| Maximum processing time | 0.027683 seconds |

### 3.2 Chunk Latency

| Metric | Result |
|---|---:|
| Average latency | 0.003175 ms |
| Median latency | 0.003200 ms |
| P95 latency | 0.004300 ms |
| Maximum latency | 0.123100 ms |
| Total latency samples | 50,000 |

### 3.3 Throughput

| Run | Throughput |
|---|---:|
| Run 1 | 361,237.74 chunks/sec |
| Run 2 | 440,691.71 chunks/sec |
| Run 3 | 404,664.98 chunks/sec |
| Run 4 | 403,081.15 chunks/sec |
| Run 5 | 494,054.06 chunks/sec |

- Median throughput: **404,664.98 chunks/sec**
- Minimum throughput: **361,237.74 chunks/sec**
- Maximum throughput: **494,054.06 chunks/sec**

### 3.4 Memory Consumption

| Metric | Result |
|---|---:|
| Current traced memory | 157.03 KB |
| Peak traced memory | 157.45 KB |
| Generated events | 1,000 |
| Events in memory pass | 1,000 |

Memory profiling was performed separately using Python's `tracemalloc`.

## 4. Observations

1. The pipeline successfully processed the 10,000-chunk synthetic profiling workload after a 1,000-chunk warm-up.
2. Median throughput across five independent runs was approximately 404,664.98 chunks per second.
3. Median chunk latency was approximately 0.0032 ms.
4. P95 chunk latency was approximately 0.0043 ms.
5. The maximum observed chunk latency was 0.1231 ms.
6. Peak traced memory consumption was 157.45 KB in this Python-traced mock workload.
7. Throughput varied between runs, indicating that further repeated benchmarking may be useful to understand execution variability.
8. The profiling implementation separates latency, throughput, and memory measurement.

## 5. Conclusion

The mock audio event pipeline successfully completed the 10,000-chunk workload across repeated profiling runs.

The measurements provide a performance baseline for future optimization. The observed latency and memory figures represent a deterministic mock environment and should not be interpreted as real microphone or production performance.

Further benchmarking under hardware microphone input and realistic workloads is required before making production performance claims.

## 6. Reproduction Command

Run from the project root:

```powershell
python .\profile_audio.py
```

The script performs warm-up, five throughput measurements, five latency measurements, and a separate memory profiling pass.