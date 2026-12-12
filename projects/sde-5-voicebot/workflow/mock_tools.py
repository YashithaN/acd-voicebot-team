"""Exactly two harmless in-memory mock tools for W4 Agentic Workflow.

No real external actions, network calls, subprocesses, or filesystem mutations
are performed by these tools.
"""

from typing import Any, Dict, Mapping, Tuple

from workflow.schemas import ArgRule, RiskLevel, ToolSpec
from workflow.tool_registry import ToolRegistry


_MOCK_COURSE_NOTES: Mapping[Tuple[str, str], str] = {
    ("CS-402", "speech_recognition"): (
        "CS-402 Module 3: Speech-to-text pipelines use 16kHz mono PCM framing, "
        "bounded buffers, and confidence-gated finalization."
    ),
    ("CS-402", "lab_deadline"): (
        "CS-402 Lab Milestone: Voicebot integration review is scheduled for Friday 16:00 IST."
    ),
    ("CS-402", "agentic_workflow"): (
        "CS-402 Module 4: Consequential workflow actions require explicit human approval "
        "and idempotency-safe execution."
    ),
}

LOOKUP_ACADEMIC_NOTES_SPEC = ToolSpec(
    tool_id="lookup_academic_notes",
    name="Lookup Academic Notes",
    description="Read-only mock lookup of course syllabus and lecture notes.",
    required_scopes=("notes:read",),
    arg_schema={
        "course_code": ArgRule(
            arg_type="str",
            required=True,
            min_length=3,
            max_length=16,
            allowed_values=("CS-402", "AI-101"),
            pattern=r"^[A-Z]{2,4}-[0-9]{3}$",
        ),
        "topic": ArgRule(
            arg_type="str",
            required=True,
            min_length=2,
            max_length=40,
            allowed_values=("speech_recognition", "lab_deadline", "agentic_workflow"),
            pattern=r"^[a-z0-9_]+$",
        ),
    },
    is_consequential=False,
    is_idempotent=True,
    risk_level=RiskLevel.LOW,
    reversible=True,
    default_timeout_seconds=2.0,
    allowed_in_mock_mode=True,
)


CREATE_STUDY_REMINDER_SPEC = ToolSpec(
    tool_id="create_study_reminder",
    name="Create Study Reminder",
    description="Consequential mock action creating an in-memory study reminder.",
    required_scopes=("reminders:write",),
    arg_schema={
        "title": ArgRule(
            arg_type="str",
            required=True,
            min_length=3,
            max_length=80,
            pattern=r"^[A-Za-z0-9 _:\-]+$",
        ),
        "course_code": ArgRule(
            arg_type="str",
            required=True,
            min_length=3,
            max_length=16,
            allowed_values=("CS-402", "AI-101"),
            pattern=r"^[A-Z]{2,4}-[0-9]{3}$",
        ),
        "day": ArgRule(
            arg_type="str",
            required=True,
            allowed_values=("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"),
        ),
        "duration_minutes": ArgRule(
            arg_type="int",
            required=False,
            min_value=5,
            max_value=240,
        ),
    },
    is_consequential=True,
    is_idempotent=False,
    risk_level=RiskLevel.MEDIUM,
    reversible=True,
    default_timeout_seconds=2.0,
    allowed_in_mock_mode=True,
)


def lookup_academic_notes_handler(arguments: Mapping[str, Any]) -> Dict[str, Any]:
    """Deterministic in-memory academic notes lookup."""
    course_code = arguments["course_code"]
    topic = arguments["topic"]
    summary = _MOCK_COURSE_NOTES.get(
        (course_code, topic),
        f"Mock syllabus overview for {course_code} ({topic}).",
    )
    return {
        "mode": "mock",
        "course_code": course_code,
        "topic": topic,
        "summary": summary,
    }


def create_study_reminder_handler(arguments: Mapping[str, Any]) -> Dict[str, Any]:
    """Deterministic in-memory reminder creation (no external side effects)."""
    title = arguments["title"]
    course_code = arguments["course_code"]
    day = arguments["day"]
    duration = arguments.get("duration_minutes", 30)
    return {
        "mode": "mock",
        "reminder_id": f"rem-{course_code.lower()}-{day.lower()}",
        "title": title,
        "course_code": course_code,
        "day": day,
        "duration_minutes": duration,
        "status": "scheduled_mock",
    }


DEFAULT_MOCK_TOOLS: Tuple[Tuple[ToolSpec, Any], ...] = (
    (LOOKUP_ACADEMIC_NOTES_SPEC, lookup_academic_notes_handler),
    (CREATE_STUDY_REMINDER_SPEC, create_study_reminder_handler),
)


def register_default_mock_tools(registry: ToolRegistry) -> ToolRegistry:
    """Register the exact two harmless mock tools on the given ToolRegistry."""
    for spec, handler in DEFAULT_MOCK_TOOLS:
        if not registry.is_registered(spec.tool_id):
            registry.register(spec, handler)
    return registry
