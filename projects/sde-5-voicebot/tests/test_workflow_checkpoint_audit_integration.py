"""Week 3 tests: checkpoints, resume, recovery, audit trail, progress, and integrations."""

import pytest

from speech_to_text.fake_transcriber import FakeTranscriber
from speech_to_text.orchestrator import SpeechToTextOrchestrator
from speech_to_text.schemas import TranscriptEvent, TranscriptSegment

from workflow import (
    ArgRule,
    BackendApprovalBridge,
    CheckpointError,
    LOOKUP_ACADEMIC_NOTES_SPEC,
    ReasoningProposalAdapter,
    RiskLevel,
    StepStatus,
    ToolRegistry,
    ToolSpec,
    TranscriptToWorkflowAdapter,
    WorkflowCheckpoint,
    WorkflowEngine,
    WorkflowPlan,
    WorkflowState,
    WorkflowStep,
    register_default_mock_tools,
)


def test_checkpoint_pause_resume_and_tamper_detection():
    call_counts = {"step1": 0}
    registry = ToolRegistry()

    def counted_lookup(args):
        call_counts["step1"] += 1
        return {"summary": "Mock notes", "count": call_counts["step1"]}

    registry.register(LOOKUP_ACADEMIC_NOTES_SPEC, counted_lookup)
    engine = WorkflowEngine(registry=registry)

    plan = WorkflowPlan(
        workflow_id="wf-pause-resume",
        name="Pause Resume",
        granted_scopes=("notes:read",),
        steps=(
            WorkflowStep(
                step_id="s1",
                title="First",
                tool_id="lookup_academic_notes",
                arguments={"course_code": "CS-402", "topic": "lab_deadline"},
                idempotency_key="k-pr-1",
            ),
            WorkflowStep(
                step_id="s2",
                title="Second",
                tool_id="lookup_academic_notes",
                arguments={"course_code": "CS-402", "topic": "agentic_workflow"},
                depends_on=("s1",),
                idempotency_key="k-pr-2",
            ),
        ),
    )

    runtime = engine.submit(plan)
    runtime.state_machine.transition(WorkflowState.RUNNING)
    engine._execute_single_step(runtime, runtime.validated.ordered_steps[0], 2.0, 0)  # noqa: SLF001
    paused = engine.pause("wf-pause-resume", reason="Mid-run pause")
    assert paused.final_state == WorkflowState.PAUSED
    assert call_counts["step1"] == 1

    resumed = engine.resume("wf-pause-resume")
    assert resumed.final_state == WorkflowState.SUCCEEDED
    # Step 1 was completed in checkpoint -> only step 2 ran on resume
    assert call_counts["step1"] == 2
    assert resumed.outputs["s1"]["count"] == 1
    assert resumed.outputs["s2"]["count"] == 2

    ckpt = engine.checkpoint_manager.load("wf-pause-resume")
    tampered = WorkflowCheckpoint(
        checkpoint_id=ckpt.checkpoint_id,
        sequence_number=ckpt.sequence_number,
        workflow_id=ckpt.workflow_id,
        state=WorkflowState.CANCELLED,
        ordered_step_ids=ckpt.ordered_step_ids,
        completed_step_ids=ckpt.completed_step_ids,
        step_results=ckpt.step_results,
        executed_idempotency_keys=ckpt.executed_idempotency_keys,
        failed_step_id=ckpt.failed_step_id,
        created_at_ms=ckpt.created_at_ms,
        checksum=ckpt.checksum,
    )
    engine.checkpoint_manager.replace_latest_for_test("wf-pause-resume", tampered)
    with pytest.raises(CheckpointError, match="integrity"):
        engine.checkpoint_manager.load("wf-pause-resume")


def test_failed_step_recovery_never_reruns_completed_steps():
    counts = {"first": 0, "second": 0}
    should_fail = {"flag": True}

    registry = ToolRegistry()
    registry.register(
        ToolSpec(
            tool_id="first_tool",
            name="First",
            description="First tool",
            arg_schema={"k": ArgRule(arg_type="str")},
            risk_level=RiskLevel.LOW,
            is_consequential=False,
            is_idempotent=True,
        ),
        lambda args: counts.__setitem__("first", counts["first"] + 1) or {"step": 1},
    )

    def second_handler(args):
        counts["second"] += 1
        if should_fail["flag"]:
            raise RuntimeError("Transient outage")
        return {"step": 2}

    registry.register(
        ToolSpec(
            tool_id="second_tool",
            name="Second",
            description="Second tool",
            arg_schema={"k": ArgRule(arg_type="str")},
            risk_level=RiskLevel.LOW,
            is_consequential=False,
            is_idempotent=True,
        ),
        second_handler,
    )

    engine = WorkflowEngine(registry=registry)
    plan = WorkflowPlan(
        workflow_id="wf-recover",
        name="Recovery Flow",
        steps=(
            WorkflowStep(
                step_id="s1",
                title="First",
                tool_id="first_tool",
                arguments={"k": "v1"},
                idempotency_key="rec-k1",
            ),
            WorkflowStep(
                step_id="s2",
                title="Second",
                tool_id="second_tool",
                arguments={"k": "v2"},
                depends_on=("s1",),
                idempotency_key="rec-k2",
            ),
        ),
    )

    failed = engine.run(plan)
    assert failed.final_state == WorkflowState.FAILED
    assert failed.step_results["s1"].status == StepStatus.COMPLETED
    assert failed.step_results["s2"].status == StepStatus.FAILED
    assert counts["first"] == 1
    assert counts["second"] == 1

    should_fail["flag"] = False
    recovered = engine.recover("wf-recover")
    assert recovered.final_state == WorkflowState.SUCCEEDED
    assert counts["first"] == 1  # Completed step never re-executed
    assert counts["second"] == 2
    assert any(ev["event_type"] == "workflow_recovered" for ev in recovered.audit_events)


def test_stt_reasoning_and_frontend_backend_integration():
    stt = SpeechToTextOrchestrator(FakeTranscriber())
    stt.process_audio_chunk(
        {
            "chunk_id": "chunk-001",
            "sequence_number": 0,
            "start_ms": 0,
            "end_ms": 500,
            "audio_data": b"\x01\x00" * 400,
        }
    )
    stt_adapter = TranscriptToWorkflowAdapter()
    assert stt_adapter.extract_from_orchestrator(stt)

    # Error events and interim segments are safely ignored
    events = [
        TranscriptEvent(
            event_id="err-1",
            event_type="error",
            timestamp_ms=100,
            error_code="TIMEOUT",
            message="Transient",
            retryable=True,
        ),
        TranscriptEvent(
            event_id="seg-interim",
            event_type="transcript",
            timestamp_ms=200,
            segment=TranscriptSegment(
                segment_id="s-int",
                chunk_id="c-1",
                sequence_number=0,
                start_ms=0,
                end_ms=200,
                text="interim",
                confidence=0.6,
                is_final=False,
            ),
        ),
        TranscriptEvent(
            event_id="seg-final",
            event_type="transcript",
            timestamp_ms=400,
            segment=TranscriptSegment(
                segment_id="s-fin",
                chunk_id="c-1",
                sequence_number=0,
                start_ms=0,
                end_ms=400,
                text="Schedule a study reminder for CS-402 deadline",
                confidence=0.95,
                is_final=True,
            ),
        ),
    ]
    extracted = stt_adapter.extract_from_events(events, require_final=True)
    assert extracted == "Schedule a study reminder for CS-402 deadline"

    proposal = ReasoningProposalAdapter().build_proposal(
        proposal_id="prop-int-1",
        session_id="sess-int-1",
        transcript_text=extracted,
        reasoning_result={"grounded_item_ids": ["ctx-calendar"], "confidence": 0.91},
    )
    plan = proposal.to_plan(
        workflow_id="wf-int-1",
        granted_scopes=("notes:read", "reminders:write"),
    )

    registry = register_default_mock_tools(ToolRegistry())
    engine = WorkflowEngine(registry=registry)
    bridge = BackendApprovalBridge(engine)

    stream_events = []
    engine.progress_tracker.subscribe(stream_events.append)

    paused = engine.run(plan)
    assert paused.final_state == WorkflowState.AWAITING_APPROVAL
    assert len(stream_events) >= 3

    frontend_events = bridge.to_stream_events("wf-int-1")
    event_types = {ev["type"] for ev in frontend_events}
    assert event_types == {"workflow_update", "approval_requested"}

    pending_payload = bridge.get_pending_approval(paused.pending_approval_id)
    assert pending_payload["status"] == "pending"
    assert pending_payload["riskLevel"] == "medium"

    decision_res = bridge.submit_decision(
        paused.pending_approval_id,
        decision="approved",
        actor="student-1",
        reason="Confirmed via UI",
    )
    assert decision_res["executed"] is True
    assert decision_res["workflowState"] == "succeeded"

    steps_payload = bridge.get_workflow_steps("wf-int-1")
    assert all(step["status"] == "completed" for step in steps_payload)
