# W4 Agentic Workflow — Operational Runbook

**Workstream:** W4 – Agentic Workflow  
**Owner:** Team SDE-5 (Harshitha A)

---

## 1. Workflow Lifecycle State Machine

Legal workflow states (`WorkflowState`):
- `draft` -> `awaiting_approval`, `running`, `failed`, `cancelled`
- `awaiting_approval` -> `running`, `paused`, `failed`, `cancelled`
- `running` -> `awaiting_approval`, `paused`, `succeeded`, `failed`, `cancelled`
- `paused` -> `running`, `awaiting_approval`, `failed`, `cancelled`
- `succeeded`, `failed`, `cancelled` -> terminal (normal transitions rejected with `StateTransitionError`)

Recovery from `failed` is permitted **only** via `WorkflowEngine.recover(workflow_id)` after verifying the latest SHA-256 checkpoint integrity.

---

## 2. Approval Handling & Expiry Procedures

- Default approval TTL: `120,000 ms` (`DEFAULT_APPROVAL_TTL_MS`).
- When a consequential step is reached without an `APPROVED` decision:
  1. Workflow transitions to `awaiting_approval`.
  2. `ApprovalRequest` is created and persisted in `ApprovalManager`.
  3. A checkpoint is saved and `approval_requested` audit + progress events are emitted.
  4. Tool handler is **never** invoked.
- **Rejection:** Calling `submit_approval_decision(..., "rejected")` marks the request `rejected`, sets step status `rejected`, transitions workflow to `failed` (`APPROVAL_REJECTED`), and records `approval_rejected` + `workflow_failed`.
- **Expiry:** When `clock_ms >= expires_at_ms`, `expire_if_needed` / `approve` / `ensure_approved` marks the request `expired`, records `approval_expired`, and blocks execution (`APPROVAL_EXPIRED`).
- **Duplicate Requests / Decisions:** Duplicate approval creation for the same `(workflow_id, step_id)` or repeated approval/rejection on a resolved request raises `ApprovalError` and logs a rejection audit event.

---

## 3. Pause, Resume, and Failed-Step Recovery

1. **Pause:** `engine.pause(workflow_id)` transitions to `paused` and writes an integrity-checked `WorkflowCheckpoint`.
2. **Resume:** `engine.resume(workflow_id)` verifies checkpoint SHA-256 checksum, skips all `COMPLETED` steps, and runs remaining pending steps.
3. **Failed-Step Recovery:**
   - After a transient failure or timeout (`WorkflowState.FAILED`), call `engine.recover(workflow_id)`.
   - Completed steps retain their `StepResult` and committed `idempotency_key`s and **never re-execute**.
   - Only the failed step and uncompleted downstream steps are reset to `pending` and executed.

---

## 4. Incident & Failure Triage

| Symptom / Error Code | Cause | Operator Action |
|---|---|---|
| `VALIDATION_ERROR` | Cycle, missing dep, or duplicate step ID | Inspect `validation_failed` audit event and fix `WorkflowPlan` DAG. |
| `TOOL_REGISTRY_ERROR` | Unregistered tool requested | Verify tool is allow-listed in `ToolRegistry`. Do not bypass allow-list. |
| `POLICY_VIOLATION` | Missing scopes, bypass attempt, or malicious/out-of-scope args | Review `PolicyMatrix` rules and sanitize caller inputs. |
| `APPROVAL_REJECTED` / `APPROVAL_EXPIRED` | User rejected or approval timed out | Re-submit a new `WorkflowPlan` with a fresh `workflow_id` if still desired. |
| `IDEMPOTENCY_VIOLATION` | Conflicting reuse of committed `idempotency_key` | Generate unique deterministic `idempotency_key` per logical invocation. |
| `CHECKPOINT_ERROR` | Missing or checksum-mismatched checkpoint | Do not force resume; inspect storage integrity before re-running. |

---

## 5. Verification Commands

Run from `projects/sde-5-voicebot`:
```bash
python -m pytest -v
python workflow_demo.py
```
