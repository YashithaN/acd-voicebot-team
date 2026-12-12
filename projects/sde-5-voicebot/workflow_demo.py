"""End-to-end deterministic demonstration for W4 Agentic Workflow."""

from pathlib import Path

from audio.mock_source import MockAudioSource
from audio.schemas import AudioFormat
from speech_to_text.fake_transcriber import FakeTranscriber
from speech_to_text.orchestrator import SpeechToTextOrchestrator
from speech_to_text.schemas import TranscriptEvent, TranscriptSegment

from workflow.integrations import (
    BackendApprovalBridge,
    ReasoningProposalAdapter,
    TranscriptToWorkflowAdapter,
)
from workflow.mock_tools import register_default_mock_tools
from workflow.replay import (
    DeterministicClock,
    DeterministicReplayer,
    ReplayApprovalDecision,
    WorkflowRecorder,
)
from workflow.tool_registry import ToolRegistry
from workflow.executor import WorkflowEngine


def main() -> None:
    print("\n=== SDE-5 Voicebot - W4 Agentic Workflow Demo ===")

    # 1. Audio + Speech-to-Text (existing W1/W2 components preserved)
    audio_path = Path("fixtures/synthetic_audio/sample_audio.pcm")
    audio_data = audio_path.read_bytes() if audio_path.exists() else (b"\x01\x00" * 3200)
    audio_format = AudioFormat(sample_rate=16000, channels=1, sample_width=2)
    source = MockAudioSource(audio_data=audio_data, audio_format=audio_format, chunk_size=6400)
    stt = SpeechToTextOrchestrator(FakeTranscriber())

    for chunk in source.stream():
        start_ms = round(chunk.timestamp * 1000)
        stt.process_audio_chunk(
            {
                "chunk_id": f"chunk-{chunk.sequence_id + 1:03d}",
                "sequence_number": chunk.sequence_id,
                "start_ms": start_ms,
                "end_ms": start_ms + 200,
                "audio_data": chunk.data,
            }
        )

    stt_adapter = TranscriptToWorkflowAdapter()
    stt_transcript = stt_adapter.extract_from_orchestrator(stt)
    print(f"[1] STT Transcript: {stt_transcript}")

    # Append a deterministic voice command event representing user intent
    command_event = TranscriptEvent(
        event_id="evt-cmd-001",
        event_type="transcript",
        timestamp_ms=2000,
        segment=TranscriptSegment(
            segment_id="seg-cmd-001",
            chunk_id="chunk-cmd-001",
            sequence_number=99,
            start_ms=1800,
            end_ms=2000,
            text="Schedule a study reminder for CS-402 lab deadline",
            confidence=0.96,
            is_final=True,
        ),
    )
    command_text = stt_adapter.extract_from_events([command_event])

    # 2. Reasoning proposal -> WorkflowPlan
    proposal_adapter = ReasoningProposalAdapter()
    proposal = proposal_adapter.build_proposal(
        proposal_id="prop-demo-001",
        session_id="session-demo-001",
        transcript_text=command_text,
        reasoning_result={"grounded_item_ids": ["ctx-calendar"], "confidence": 0.92},
    )
    plan = proposal.to_plan(
        workflow_id="wf-demo-001",
        granted_scopes=("notes:read", "reminders:write"),
    )
    print(f"[2] Proposal intent: {proposal.intent} | Steps: {len(plan.steps)}")

    # 3. Run workflow up to approval gate
    clock = DeterministicClock(start_ms=1_700_000_000_000, step_ms=100)
    registry = register_default_mock_tools(ToolRegistry())
    engine = WorkflowEngine(registry=registry, clock_ms=clock.now_ms)
    bridge = BackendApprovalBridge(engine)

    result = engine.run(plan)
    print(f"[3] Workflow paused at state: {result.final_state.value}")
    print(f"    Pending approval ID: {result.pending_approval_id}")

    # 4. Explicit approval via backend/frontend bridge
    decision_payload = bridge.submit_decision(
        approval_id=result.pending_approval_id,
        decision="approved",
        actor="student-demo",
        reason="Confirmed Friday study reminder in demo",
    )
    final_result = engine.get_result("wf-demo-001")
    print(f"[4] Approval decision: {decision_payload['decision']} -> workflowState={decision_payload['workflowState']}")
    print(f"    Outputs: {final_result.outputs}")
    print(f"    Audit events recorded: {len(final_result.audit_events)}")

    # 5. Deterministic replay verification
    recorder = WorkflowRecorder()
    record = recorder.record(
        plan,
        approval_decisions=(
            ReplayApprovalDecision(
                step_id="step-create-reminder",
                decision="approved",
                actor="student-demo",
                reason="Confirmed Friday study reminder in demo",
            ),
        ),
    )
    replayed = DeterministicReplayer().replay(record)
    print(f"[5] Deterministic replay verified: final_state={replayed.final_state.value}")
    print("\nW4 Agentic Workflow demo completed successfully!")


if __name__ == "__main__":
    main()
