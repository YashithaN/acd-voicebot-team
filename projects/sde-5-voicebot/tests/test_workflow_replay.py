"""Week 4 deterministic replay fixture verification tests."""

from pathlib import Path

import pytest

from workflow import (
    DeterministicReplayer,
    ReplayApprovalDecision,
    ReplayError,
    ReplayRecord,
    WorkflowPlan,
    WorkflowRecorder,
    WorkflowStep,
)


REPLAY_DIR = Path("fixtures/workflow_replay")


@pytest.mark.parametrize(
    ("filename", "expected_state"),
    [
        ("approved_study_reminder_replay.json", "succeeded"),
        ("rejected_approval_replay.json", "failed"),
        ("expired_approval_replay.json", "failed"),
    ],
)
def test_committed_replay_fixtures_replay_deterministically(filename, expected_state):
    fixture_path = REPLAY_DIR / filename
    assert fixture_path.exists()
    record = ReplayRecord.load_json(fixture_path)
    ttl_ms = 60_000 if "expired" in filename else 120_000
    replayed = DeterministicReplayer().replay(record, approval_ttl_ms=ttl_ms)
    assert replayed.final_state.value == expected_state


def test_recorder_round_trip_and_mismatch_detection():
    plan = WorkflowPlan(
        workflow_id="wf-rt",
        name="Round Trip",
        granted_scopes=("notes:read", "reminders:write"),
        steps=(
            WorkflowStep(
                step_id="s1",
                title="Notes",
                tool_id="lookup_academic_notes",
                arguments={"course_code": "CS-402", "topic": "agentic_workflow"},
                idempotency_key="rt-s1",
            ),
            WorkflowStep(
                step_id="s2",
                title="Reminder",
                tool_id="create_study_reminder",
                arguments={"title": "Review", "course_code": "CS-402", "day": "Friday"},
                depends_on=("s1",),
                idempotency_key="rt-s2",
            ),
        ),
    )
    recorded = WorkflowRecorder().record(
        plan,
        approval_decisions=(
            ReplayApprovalDecision(step_id="s2", decision="approved", actor="tester"),
        ),
    )
    rebuilt = ReplayRecord.from_dict(recorded.to_dict())
    DeterministicReplayer().replay(rebuilt)

    tampered_dict = recorded.to_dict()
    tampered_dict["expected_final_state"] = "cancelled"
    tampered = ReplayRecord.from_dict(tampered_dict)
    with pytest.raises(ReplayError, match="final_state mismatch"):
        DeterministicReplayer().replay(tampered)
