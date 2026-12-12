# W4 Agentic Workflow — Policy Matrix

**Project:** SDE-5 Voicebot (`projects/sde-5-voicebot`)  
**Workstream:** W4 – Agentic Workflow  
**Execution Mode:** Mock-Only (`MOCK_EXECUTION_ONLY = True`)

---

## 1. Tool & Action Policy Matrix

| Tool ID | Action Type | Consequential | Idempotent | Risk Level | Required Scope | Approval Policy | Retry Policy | Timeout Bound |
|---|---|---|---|---|---|---|---|---|
| `lookup_academic_notes` | Read-only mock lookup | `False` | `True` | `low` | `notes:read` | Optional (runs automatically unless step explicitly sets `requires_approval=True`) | Bounded retries `0..3` | `0 < t <= 30.0s` (default `2.0s`) |
| `create_study_reminder` | Mock state mutation | `True` | `False` | `medium` | `reminders:write` | **Mandatory** (`awaiting_approval`; cannot be bypassed with `requires_approval=False`) | **Prohibited** (`max_retries` must be `0`) | `0 < t <= 30.0s` (default `2.0s`) |

---

## 2. Enforcement Rules (`workflow/policy.py`)

1. **Allow-List Only:** Only tools registered in `ToolRegistry` can be validated or executed (`ToolRegistryError` otherwise).
2. **Mock-Only Guard:** Any `ToolSpec` with `allowed_in_mock_mode=False` is blocked when `MOCK_EXECUTION_ONLY=True`.
3. **No Approval Bypass:** Consequential tools (`is_consequential=True`) or elevated-risk tools (`medium`/`high`) raise `PolicyViolationError` if a step sets `requires_approval=False`.
4. **Least-Privilege Scopes:** `plan.granted_scopes` must cover `tool_spec.required_scopes`. Any `step.permission_scopes` outside `plan.granted_scopes` is rejected as privilege escalation.
5. **Idempotent-Only Retries:** Setting `max_retries > 0` on a non-idempotent tool raises `PolicyViolationError`. Retries are capped at `POLICY_MAX_RETRIES = 3`.
6. **Strict Argument & Target Validation:**
   - Unknown/extra argument keys are rejected.
   - Missing required arguments, type mismatches (including `bool` passed as `int`), out-of-range numbers, and disallowed enum/pattern values are rejected.
   - Control characters, path traversal (`../`, `..\`), shell metacharacters (`;`, `&&`, `||`, `` ` ``, `$(`), HTML/script tags, SQL injection patterns, and external URIs (`http://`, `https://`, `file://`, `ftp://`) are rejected across arguments and `target_resource`.
