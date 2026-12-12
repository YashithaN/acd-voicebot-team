# Safe-Tool Development Guide

**Scope:** Adding or updating tools in `projects/sde-5-voicebot/workflow/`

---

## 1. Core Safety Invariants

1. **Mock-Only by Default:** All W4 tools must operate purely in memory with deterministic outputs. Never perform network calls, subprocess execution, shell commands, or arbitrary filesystem writes.
2. **Single Allow-List Registration:** Every tool must declare an immutable `ToolSpec` and be explicitly registered in `ToolRegistry`. Dynamic eval or unallow-listed dispatch is prohibited.
3. **Explicit Classification:**
   - Set `is_consequential=True` for any state-changing or user-visible action.
   - Set `is_idempotent=False` unless repeating the exact call has zero duplicate side effects.
   - Assign `risk_level` (`low`, `medium`, `high`) and `reversible` accurately.

---

## 2. Strict Argument Schema (`ArgRule`)

Every accepted argument must be declared in `ToolSpec.arg_schema`:
- Define explicit `arg_type` (`"str"`, `"int"`, `"float"`, `"bool"`).
- Prefer `allowed_values` and strict `pattern` regexes over free-form strings.
- Set tight `min_length`/`max_length` or `min_value`/`max_value` bounds.
- `PolicyMatrix` automatically rejects unknown argument keys, missing required fields, control characters, path traversal (`../`), shell tokens, script tags, SQL injection patterns, and external URIs.

---

## 3. Scopes, Timeouts, and Retries

- Declare minimal `required_scopes` (e.g., `("notes:read",)`).
- Choose a realistic `default_timeout_seconds` (`<= 30.0s`).
- Never mark a non-idempotent tool as retryable (`is_idempotent=False` enforces `max_retries == 0`).

---

## 4. Checklist Before Submitting a Tool PR

- [ ] `ToolSpec` added with typed `ArgRule`s and minimal scopes.
- [ ] Handler is deterministic, side-effect-free (mock-only), and returns a JSON-serializable `dict`.
- [ ] Malicious and out-of-scope arguments tested in `tests/`.
- [ ] Consequential tool tested to confirm execution is blocked without explicit valid approval.
- [ ] Deterministic replay fixture updated/added if tool participates in standard flows.
