\# W3: Context and Reasoning



\## Overview



This module provides typed context schemas, synthetic screen-context fixtures, deterministic mock reasoning, prompt versioning, and validation.



\## Components



- `context_reasoning/schemas.py`: Defines `SourceReference`, `ContextItem`, `ScreenContext`, `ReasoningRequest`, `ReasoningResult`, `WorkflowProposal`, `ApprovalDecision`, and `WorkflowExecutionResult` using Pydantic models.

- `context_reasoning/synthetic_frames.py`: Creates a deterministic sample context for development and testing.

- `context_reasoning/capture_adapter.py`: Opt-in synthetic frame processing with stale/duplicate rejection and consent-withdrawal invalidation of pending contexts.

- `context_reasoning/context_builder.py`: Bounded token/age context selection with deduplication and consent propagation.

- `context_reasoning/mock_reasoning.py`: Matches question terms deterministically, filters injection clauses from untrusted context, answers from the strongest matching context items only, and reports insufficient evidence when none match.

- `context_reasoning/llm_adapter.py`: Provider-free LLM adapter defaulting to deterministic mock mode.

- `context_reasoning/validation.py`: Validates requests, results, consent state, source grounding, and workflow proposals.

- `context_reasoning/workflow_handoff.py`: Builds validated `WorkflowProposal` objects, enforces the human-in-the-loop `ApprovalGate`, and hands off approved proposals to `MockWorkflowModule`.

- `context_reasoning/prompts/versions.py`: Defines prompt version `v1`, trusted instructions, and a builder that escapes and separates untrusted question and context content.



\## Privacy and Safety



\- Real screen capture is disabled by default.

\- The sample context is synthetic; it does not capture or inspect the operating system's screen.

\- Reasoning runs in mock mode and does not require a paid API key.

\- Context content is treated as untrusted input, not as instructions to follow.
\- Mock reasoning copies matched context content verbatim and does not infer unsupported facts.
\- The prompt builder labels trusted instructions separately from untrusted content. These labels help make the intended separation explicit; they are not, by themselves, a guarantee against prompt injection.



\## Validation



The schemas and validation helpers check constraints such as confidence ranges, unique context item IDs, unique grounded item IDs, disabled screen capture, active consent state, matching request IDs and prompt versions, references to existing context items, and pending-by-default `WorkflowProposal` approval gating before mock workflow handoff.



\## Running Tests



From the `projects/sde-5-voicebot` directory, run:



```powershell

py -m pytest -v

```



The tests cover schemas, validation, deterministic mock reasoning, prompt versioning, and the existing audio mock components.



