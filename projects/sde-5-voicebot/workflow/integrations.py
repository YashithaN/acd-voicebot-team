"""Integration adapters connecting W4 Workflow to Speech-to-Text, Reasoning, and Frontend/Backend."""

from typing import Any, Dict, Iterable, List, Optional, Sequence

from speech_to_text.orchestrator import SpeechToTextOrchestrator
from speech_to_text.schemas import TranscriptEvent, TranscriptSegment
from workflow.executor import WorkflowEngine
from workflow.schemas import (
    ApprovalRequest,
    ApprovalStatus,
    StepStatus,
    WorkflowProposal,
    WorkflowResult,
    WorkflowStep,
    WorkflowValidationError,
)


class TranscriptToWorkflowAdapter:
    """Safely extracts finalized transcript text from SpeechToTextOrchestrator or events."""

    def extract_from_orchestrator(
        self,
        orchestrator: SpeechToTextOrchestrator,
        require_final: bool = True,
    ) -> str:
        """Read segments from SpeechToTextOrchestrator without mutating STT state."""
        segments = orchestrator.get_segments()
        return self.extract_from_segments(segments, require_final=require_final)

    def extract_from_segments(
        self,
        segments: Iterable[TranscriptSegment],
        require_final: bool = True,
    ) -> str:
        """Build deterministic text from ordered TranscriptSegments."""
        selected = [
            seg
            for seg in sorted(segments, key=lambda s: (s.sequence_number, s.start_ms))
            if (not require_final or seg.is_final) and seg.text.strip()
        ]
        if not selected:
            raise WorkflowValidationError("No usable transcript segments available for workflow.")
        return " ".join(seg.text.strip() for seg in selected)

    def extract_from_events(
        self,
        events: Iterable[TranscriptEvent],
        require_final: bool = True,
    ) -> str:
        """Extract transcript text from TranscriptEvents, safely ignoring error events."""
        segments = [
            ev.segment
            for ev in events
            if ev.event_type == "transcript" and ev.segment is not None
        ]
        return self.extract_from_segments(segments, require_final=require_final)


class ReasoningProposalAdapter:
    """Converts transcript + optional W3 reasoning output into a validated WorkflowProposal.

    Compatible with W3 `context_reasoning` (`ReasoningResult` / `ScreenContext` on
    `feature/nischal-week2`) via structural duck typing so no duplicate reasoning
    schemas are created here.
    """

    def build_proposal(
        self,
        proposal_id: str,
        session_id: str,
        transcript_text: str,
        reasoning_result: Optional[Any] = None,
        created_at_ms: int = 1_000_000,
    ) -> WorkflowProposal:
        """Create a safe WorkflowProposal from transcript and optional reasoning context."""
        if not isinstance(transcript_text, str) or not transcript_text.strip():
            raise WorkflowValidationError("transcript_text must be non-empty.")

        lowered = transcript_text.lower()
        grounded_ids: List[str] = []
        confidence = 0.85

        if reasoning_result is not None:
            raw_ids = getattr(reasoning_result, "grounded_item_ids", ())
            if isinstance(reasoning_result, dict):
                raw_ids = reasoning_result.get("grounded_item_ids", ())
            grounded_ids = [str(item) for item in raw_ids]
            raw_conf = (
                reasoning_result.get("confidence", 0.85)
                if isinstance(reasoning_result, dict)
                else getattr(reasoning_result, "confidence", 0.85)
            )
            confidence = float(raw_conf)

        if "reminder" in lowered or "schedule" in lowered or "deadline" in lowered:
            intent = "lookup_and_schedule_study_reminder"
            steps = (
                WorkflowStep(
                    step_id="step-lookup-notes",
                    title="Lookup Academic Notes",
                    description="Retrieve CS-402 lab milestone details from mock notes.",
                    tool_id="lookup_academic_notes",
                    arguments={"course_code": "CS-402", "topic": "lab_deadline"},
                    idempotency_key=f"{proposal_id}-lookup",
                    max_retries=1,
                    permission_scopes=("notes:read",),
                    target_resource="mock://notes/CS-402",
                ),
                WorkflowStep(
                    step_id="step-create-reminder",
                    title="Create Study Reminder",
                    description="Schedule a personal study reminder for Friday lab review.",
                    tool_id="create_study_reminder",
                    arguments={
                        "title": "Friday CS-402 Lab Review",
                        "course_code": "CS-402",
                        "day": "Friday",
                        "duration_minutes": 45,
                    },
                    depends_on=("step-lookup-notes",),
                    idempotency_key=f"{proposal_id}-reminder",
                    permission_scopes=("reminders:write",),
                    target_resource="mock://planner/reminders",
                ),
            )
        else:
            intent = "lookup_academic_notes"
            topic = (
                "speech_recognition"
                if "speech" in lowered or "recognition" in lowered
                else "agentic_workflow"
            )
            steps = (
                WorkflowStep(
                    step_id="step-lookup-notes",
                    title="Lookup Academic Notes",
                    description="Retrieve grounded mock academic notes.",
                    tool_id="lookup_academic_notes",
                    arguments={"course_code": "CS-402", "topic": topic},
                    idempotency_key=f"{proposal_id}-lookup",
                    max_retries=1,
                    permission_scopes=("notes:read",),
                    target_resource="mock://notes/CS-402",
                ),
            )

        return WorkflowProposal(
            proposal_id=proposal_id,
            session_id=session_id,
            source_transcript=transcript_text.strip(),
            intent=intent,
            suggested_steps=steps,
            confidence=confidence,
            grounded_item_ids=tuple(grounded_ids),
            requires_confirmation=True,
            created_at_ms=created_at_ms,
        )


class BackendApprovalBridge:
    """Projects WorkflowEngine state to backend/frontend approval contracts.

    Shapes match `frontend/src/types/workflow.ts` and `frontend/src/types/api.ts`
    (`WorkflowStep`, `PendingApproval`, `ApprovalDecisionResult`, `SessionStreamEvent`).
    """

    def __init__(self, engine: WorkflowEngine) -> None:
        self._engine = engine

    def to_frontend_approval(self, req: ApprovalRequest) -> Dict[str, Any]:
        """Serialize ApprovalRequest into frontend PendingApproval schema."""
        status_map = {
            ApprovalStatus.PENDING: "pending",
            ApprovalStatus.APPROVED: "approved",
            ApprovalStatus.REJECTED: "rejected",
            ApprovalStatus.EXPIRED: "timed_out",
        }
        return {
            "approvalId": req.approval_id,
            "actionName": req.action_name,
            "summary": req.summary,
            "targetResource": req.target_resource,
            "riskLevel": req.risk_level.value,
            "riskReasons": list(req.risk_reasons),
            "reversible": req.reversible,
            "expiresAtMs": req.expires_at_ms,
            "status": status_map[req.status],
        }

    def get_workflow_steps(self, workflow_id: str) -> List[Dict[str, Any]]:
        """Return frontend WorkflowStep list for workflow_id."""
        result = self._engine.get_result(workflow_id)
        runtime = self._engine._get_runtime(workflow_id)  # noqa: SLF001
        steps_payload: List[Dict[str, Any]] = []
        for step in runtime.validated.ordered_steps:
            res = result.step_results[step.step_id]
            status_val = (
                "failed" if res.status == StepStatus.CANCELLED else res.status.value
            )
            steps_payload.append(
                {
                    "id": step.step_id,
                    "title": step.title,
                    "description": step.description or step.title,
                    "status": status_val,
                    "updatedAtMs": res.completed_at_ms or res.started_at_ms or 0,
                }
            )
        return steps_payload

    def get_pending_approval(self, approval_id: str) -> Dict[str, Any]:
        """Return frontend PendingApproval dictionary for approval_id."""
        req = self._engine.approval_manager.expire_if_needed(approval_id)
        return self.to_frontend_approval(req)

    def submit_decision(
        self,
        approval_id: str,
        decision: str,
        actor: str = "user",
        reason: str = "",
    ) -> Dict[str, Any]:
        """Submit approval/rejection and return frontend ApprovalDecisionResult + workflowState."""
        workflow_result: WorkflowResult = self._engine.submit_approval_decision(
            approval_id=approval_id,
            decision=decision,
            actor=actor,
            reason=reason,
        )
        req = self._engine.approval_manager.get_request(approval_id)
        step_res = workflow_result.step_results.get(req.step_id)
        executed = bool(step_res and step_res.status == StepStatus.COMPLETED)
        return {
            "approvalId": req.approval_id,
            "actionName": req.action_name,
            "decision": decision,
            "executed": executed,
            "resolvedAtMs": req.decided_at_ms or 0,
            "message": req.decision_reason or f"Approval {decision}.",
            "workflowState": workflow_result.final_state.value,
        }

    def to_stream_events(self, workflow_id: str) -> List[Dict[str, Any]]:
        """Build frontend SessionStreamEvent list for workflow_update & approval_requested."""
        events: List[Dict[str, Any]] = [
            {
                "type": "workflow_update",
                "steps": self.get_workflow_steps(workflow_id),
            }
        ]
        result = self._engine.get_result(workflow_id)
        if result.pending_approval_id:
            events.append(
                {
                    "type": "approval_requested",
                    "approval": self.get_pending_approval(result.pending_approval_id),
                }
            )
        return events
