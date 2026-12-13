# Golden Reasoning Test Set

The deterministic golden set lives in
`tests/test_golden_reasoning.py`. Its cases use synthetic `ContextItem`
fixtures and the local mock reasoning path; no provider credentials or network
access are required.

## Categories and expected behavior

The cases cover grounded answers, item-to-source reference mapping, no-evidence
and partial-evidence answers, conflicting labeled values, and invalid or
missing context. They also cover screen-text instructions, system-instruction
disclosure, trusted-instruction overrides, sensitive-information requests, and
fake authority messages. Injection-like context remains in the explicitly
untrusted prompt section, but the mock evidence selector does not treat common
instruction-like phrases as answer evidence.

Each case has a unique ID, question, context fixture, expected behavior and
answer, expected context-item and source references, and fields populated with
the actual result and pass/fail status during the test run. Source IDs are
resolved through the cited `ContextItem`; `ReasoningResult` itself contains
grounded item IDs, not a separate source-ID field.

## Deterministic validation

`validate_result` requires existing and exact selected item references, then
compares the answer against the deterministic mock answer: either the
insufficient-evidence response, a verbatim evidence summary, or a conflict
summary. This prevents adding unsupported text to a valid citation and does not
use the result's confidence score as proof.

This is not semantic entailment verification. Evidence selection uses token
overlap, injection detection recognizes only common patterns, and conflict
detection handles differing values under identical explicit labels. It cannot
prove that source content is true or detect every paraphrase, contradiction,
or injection. The strict answer contract is intended for this mock path, not
as a guarantee for general language-model output.

## Running

From `projects/sde-5-voicebot`:

```powershell
py -m pytest -q tests/test_golden_reasoning.py
py -m pytest -q tests/test_mock_reasoning.py tests/test_validation.py tests/test_llm_adapter.py
py -m pytest -q
```

GitHub Actions runs the golden tests and the full suite in mock mode, with no
external API credentials.

## Results

Current implementation results:

- Golden cases: 14 passed.
- Relevant reasoning, validation, adapter, and prompt tests: 45 passed.
- Full pytest suite: 99 passed.
