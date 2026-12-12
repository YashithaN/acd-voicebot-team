# W4 Agentic Workflow — Integration Contracts & Dependencies

## 1. Speech-to-Text Integration (Available on `team/sde-5-voicebot`)
- Adapter: `workflow.integrations.TranscriptToWorkflowAdapter`
- Consumes `speech_to_text.orchestrator.SpeechToTextOrchestrator`, `TranscriptSegment`, and `TranscriptEvent` directly without modifying any `speech_to_text/` modules.
- Filters out interim segments (when `require_final=True`) and ignores error events safely.

## 2. Context & Reasoning Proposal Integration (Dependency on W3 `context_reasoning`)
- Note: On `team/sde-5-voicebot`, the W3 `context_reasoning` package (developed on `feature/nischal-week2`) is not yet merged.
- Adapter: `workflow.integrations.ReasoningProposalAdapter`
- Uses structural duck typing (`grounded_item_ids`, `confidence`) compatible with both `dict` payloads and `context_reasoning.schemas.ReasoningResult` objects, converting them into `workflow.schemas.WorkflowProposal` -> `WorkflowPlan` without duplicating reasoning schemas.

## 3. Backend Approval State & Frontend Interface (Dependency on W6 `frontend`)
- Note: On `team/sde-5-voicebot`, the W6 `frontend` UI (developed on `feature/yashitha-w6-frontend`) is not yet merged.
- Adapter: `workflow.integrations.BackendApprovalBridge`
- Emits JSON-compatible payloads matching `frontend/src/types/workflow.ts` and `frontend/src/types/api.ts`:
  - `WorkflowStep` (`id`, `title`, `description`, `status`, `updatedAtMs`)
  - `PendingApproval` (`approvalId`, `actionName`, `summary`, `targetResource`, `riskLevel`, `riskReasons`, `reversible`, `expiresAtMs`, `status`)
  - `ApprovalDecisionResult` (`approvalId`, `actionName`, `decision`, `executed`, `resolvedAtMs`, `message`)
  - `SessionStreamEvent` (`workflow_update`, `approval_requested`)
