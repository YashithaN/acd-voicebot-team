# Week 4 - Data Handling, Privacy and Retention

## 1. Purpose

This document explains how the AcademiaAI Voicebot handles synthetic screen-context data, sensitive information, consent, and reasoning requests.

## 2. Data Captured

- The current implementation accepts caller-supplied synthetic frame bytes.
- It does not capture the operating system screen or access the user's desktop.
- Frame processing is disabled by default.
- Explicit opt-in is required before processing.
- Frame size, age, duplicate IDs, and sampling intervals are checked.

## 3. Data Processing

- Synthetic frame bytes are processed in memory.
- The mock vision adapter produces synthetic OCR-like text.
- Context items are filtered, ranked, deduplicated, and limited by an approximate token budget.
- The default reasoning client is a deterministic local mock client.
- No external API credentials are required for mock mode.

## 4. Sensitive Information and Redaction

Before reasoning is passed to the client, the adapter redacts common sensitive patterns, including:

- Email addresses.
- Assigned credentials such as API keys, passwords, secrets, and tokens.
- Bearer tokens and JWTs.
- Common API key formats.
- US phone numbers.

The redaction logic also processes context text and relevant identifiers.

Redaction is pattern-based. It cannot guarantee detection of every secret, personal identifier, international phone number, or sensitive information expressed in an unfamiliar format.

## 5. External Processing

- The default client is the local MockLLMClient.
- A custom LLM client requires external_processing_enabled=True.
- The request is redacted before it is passed to the configured client.
- External provider processing and retention are outside this repository's control.
- Before enabling an external provider, its privacy, security, and data-retention terms must be reviewed.

## 6. Consent and Withdrawal

- Capture consent is inactive by default.
- Explicit opt-in starts a consent generation.
- Revoking consent invalidates application-held contexts and active reasoning requests.
- Stored context content and identifiers are replaced with an invalidation marker, and context item collections are cleared.
- Active request cancellation is checked before accepting a reasoning result.
- A result from a revoked consent session is rejected.

A synchronous external client operation cannot necessarily be forcibly terminated by this application. Its result is rejected if consent has been revoked before completion.

## 7. Retention and Storage

- The capture adapter does not write synthetic frame bytes to disk.
- The inspected context-reasoning implementation does not define a persistent database or file-based retention period for captured frames.
- Context is held in application memory and tracked by the consent session.
- The context builder uses a default maximum context age of 3600 seconds (one hour) when filtering items. This is a context-selection limit, not a guaranteed deletion schedule.
- Consent withdrawal invalidates and clears contexts tracked by the session.
- Python runtime memory reclamation and external provider retention are not guaranteed by this application.

## 8. Logging

- Latency logs record stage names and execution durations.
- The LLM adapter uses generic status messages and exception types rather than logging raw request content.
- Sensitive inputs should not be added to application logs.

## 9. Limitations

- Synthetic frame processing is not a production screen-capture implementation.
- Redaction is pattern-based and is not a complete data-loss-prevention system.
- In-memory invalidation does not guarantee secure memory erasure.
- External provider retention depends on the provider's own policies.
- The one-hour context age setting is used for selection, not as a universal retention guarantee.

## 10. Summary

The current implementation prioritizes opt-in processing, in-memory synthetic frame handling, pattern-based redaction, local mock reasoning, and consent-based context invalidation. Production deployment would require additional review of real capture permissions, provider policies, secure storage, and retention controls.
