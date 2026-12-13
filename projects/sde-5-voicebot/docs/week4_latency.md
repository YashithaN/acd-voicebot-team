# Week 4 - Per-Stage Latency Instrumentation

## 1. Objective

The objective of latency instrumentation is to measure the execution time of important processing stages in the AcademiaAI Voicebot. This helps identify performance bottlenecks and understand how long each operation takes.

## 2. Implementation

A reusable decorator named `measure_latency()` is implemented in:

`context_reasoning/latency.py`

It uses Python's `time.perf_counter()` to measure elapsed execution time and converts the duration into milliseconds.

The decorator logs the stage name and execution duration without recording function arguments or sensitive content.

## 3. Instrumented Stages

The following five stages have been instrumented:

1. Context Building - Measures filtering, ranking, deduplication and preparation of context.
2. Prompt Construction - Measures the creation of prompts with trusted instructions and untrusted context.
3. Mock Reasoning - Measures deterministic reasoning using available context.
4. LLM Completion - Measures the overall completion operation, including client processing and retries.
5. Result Validation - Measures validation of the generated reasoning result and its evidence references.

Prompt construction is measured when `build_prompt()` is invoked. It is not necessarily executed in every mock-mode request.

## 4. Example Log Output

`stage_latency stage=context_build duration_ms=2.345`

`stage_latency stage=mock_reasoning duration_ms=1.125`

The values above are illustrative examples, not measured benchmark results.

## 5. Privacy and Security

- Function arguments and user context are not included in latency logs.
- Sensitive information is not intentionally recorded by the latency decorator.
- Existing privacy redaction and consent checks remain unchanged.
- The instrumentation does not require external API credentials.

## 6. Error Handling

Latency is logged inside a `finally` block. Therefore, execution duration is recorded even if the measured function raises an exception. The original exception is allowed to propagate.

## 7. Testing and Verification

Four dedicated latency tests verify:
- Stage name and execution duration are logged.
- Exceptions still produce latency logs.
- Function return values remain unchanged.
- Sensitive function arguments are not included in latency logs.

Latest full-suite verification:
- Total tests passed: 221
- Failed tests: 0
- Execution time: 1.81 seconds
- Git whitespace validation: `git diff --check` passed.

These results reflect the latest local test run and are not a claim that GitHub Actions has passed.

## 8. Limitations

- Measurements represent local function execution time and may vary between runs.
- Nested stages can overlap; their durations should not be added together.
- Prompt construction is measured only when that function is called.
- These measurements do not independently establish production network latency or real-world LLM response performance.

## 9. Conclusion

Per-stage latency instrumentation has been added to the AcademiaAI Voicebot to improve performance visibility. The implementation uses a reusable timing decorator, privacy-safe logging and automated tests to verify its behavior.
