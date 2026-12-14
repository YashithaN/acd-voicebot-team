from __future__ import annotations

import asyncio
import os
import time
from typing import Literal

from audio.schemas import AudioChunk, AudioFormat
from backend.recognition import SpeechStream
from backend.assistant import Conversation
from context_reasoning.item_queries import ReadContext
from backend.reminders import ReminderStore
import sqlite3
import uuid
from dataclasses import dataclass, field
from typing import Any

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field


def now_ms() -> int:
    return int(time.time() * 1000)


app = FastAPI(title="SDE-5 Voice Bot API", version="1.0.0")

ORIGINS = [origin.strip() for origin in os.getenv(
    "VOICEBOT_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173"
).split(",") if origin.strip()]
PCM_PROTOCOL = "pcm16le.16000.mono.20ms"
PCM_FORMAT = AudioFormat(16000, 1)
FRAME_BYTES = PCM_FORMAT.sample_rate * PCM_FORMAT.frame_size // 50

app.add_middleware(
    CORSMiddleware,
    allow_origins=ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


DEVICES = [
    {"id": "mock-mic-1", "name": "Mock Microphone", "isMock": True},
    {
        "id": "mock-headset-2",
        "name": "Mock Studio Headset (16kHz PCM)",
        "isMock": True,
    },
]

BASE_CONTEXT = [
    {
        "id": "ctx-syllabus",
        "title": "CS-402 Artificial Intelligence Syllabus",
        "type": "course_syllabus",
        "excerpt": "Speech recognition pipelines, acoustic framing and bounded streaming buffers.",
        "active": True,
        "lastUpdatedMs": 1700000000000,
    },
    {
        "id": "ctx-notes",
        "title": "Week 3 Lecture Notes - STT & Confidence Scoring",
        "type": "lecture_notes",
        "excerpt": "Interim hypotheses may update before finalization. Final segments retain confidence scores.",
        "active": True,
        "lastUpdatedMs": 1700000120000,
    },
    {
        "id": "ctx-calendar",
        "title": "Academic Calendar - Lab Deadlines",
        "type": "academic_calendar",
        "excerpt": "Voicebot integration review milestone scheduled for Friday 16:00 IST.",
        "active": False,
        "lastUpdatedMs": 1700000240000,
    },
]

WORKFLOW_TITLES = [
    ("step-capture", "Audio Capture & Framing",
     "Mock capture using a deterministic audio source."),
    ("step-transcribe", "Speech-to-Text Recognition",
     "Generate interim and final en-IN transcript segments."),
    ("step-intent", "Academic Context Grounding",
     "Match spoken request against enabled course context."),
    ("step-approval", "User Approval Gate",
     "Explicit confirmation is required before an action."),
    ("step-complete", "Action Execution",
     "Execute only after explicit approval."),
]


class StartSessionRequest(BaseModel):
    captureMode: Literal["demo", "browser", "hybrid"] = "demo"
    deviceName: str
    permissionState: str
    scenario: str = "normal"
    privacySettings: dict[str, Any] = Field(default_factory=dict)


class ApprovalRequest(BaseModel):
    decision: str


@dataclass
class Session:
    session_id: str
    device_name: str
    permission_state: str
    scenario: str
    screen_opt_in: bool
    hybrid: bool = False
    browser: bool = False
    frames: int = 0
    audio_socket: WebSocket | None = None
    audio_state: str = "running"
    connection_state: str = "connected"
    started_at_ms: int = field(default_factory=now_ms)
    paused_at_ms: int | None = None
    stopped_at_ms: int | None = None
    reconnect_attempts: int = 0
    vad_active: bool = True
    steps: list[dict[str, Any]] = field(default_factory=list)
    approval: dict[str, Any] | None = None
    read_context: ReadContext | None = None
    history: list[dict[str, Any]] = field(default_factory=list)
    subscribers: set[asyncio.Queue] = field(default_factory=set)
    task: asyncio.Task | None = None


sessions: dict[str, Session] = {}
executed_actions: list[dict[str, Any]] = []
screen_context_enabled = False


def session_or_404(session_id: str) -> Session:
    session = sessions.get(session_id)
    if session is None:
        raise HTTPException(404, "Voice session was not found.")
    return session


def session_payload(s: Session) -> dict[str, Any]:
    return {
        "sessionId": s.session_id,
        "audioState": s.audio_state,
        "permissionState": s.permission_state,
        "selectedDevice": s.device_name,
        "connectionState": s.connection_state,
        "isMockMode": not s.browser,
        "framesReceived": s.frames,
        "startedAtMs": s.started_at_ms,
        "pausedAtMs": s.paused_at_ms,
        "stoppedAtMs": s.stopped_at_ms,
        "reconnectAttempts": s.reconnect_attempts,
        "bufferDroppedChunks": 0,
        "vadActive": s.vad_active,
    }


def workflow_steps() -> list[dict[str, Any]]:
    stamp = now_ms()
    return [
        {
            "id": step_id,
            "title": title,
            "description": description,
            "status": "pending",
            "updatedAtMs": stamp,
        }
        for step_id, title, description in WORKFLOW_TITLES
    ]


def emit(s: Session, event: dict[str, Any]) -> None:
    s.history.append(event)
    for queue in tuple(s.subscribers):
        try:
            queue.put_nowait(event)
        except asyncio.QueueFull:
            pass


def emit_workflow(s: Session) -> None:
    emit(s, {
        "type": "workflow_update",
        "steps": [dict(step) for step in s.steps],
    })


def update_step(s: Session, step_id: str, status: str, description: str | None = None) -> None:
    for step in s.steps:
        if step["id"] == step_id:
            step["status"] = status
            step["updatedAtMs"] = now_ms()
            if description is not None:
                step["description"] = description


def transcript_event(
    event_id: str,
    chunk_id: str,
    sequence: int,
    text: str,
    confidence: float,
    is_final: bool,
    start_ms: int,
    end_ms: int,
) -> dict[str, Any]:
    stamp = now_ms()
    return {
        "type": "transcript_event",
        "event": {
            "event_id": event_id,
            "event_type": "transcript",
            "timestamp_ms": stamp,
            "segment": {
                "segment_id": event_id.replace("evt", "seg"),
                "chunk_id": chunk_id,
                "sequence_number": sequence,
                "start_ms": start_ms,
                "end_ms": end_ms,
                "text": text,
                "confidence": confidence,
                "is_final": is_final,
                "language": "en-IN",
            },
        },
    }


def make_approval(high_risk: bool) -> dict[str, Any]:
    stamp = now_ms()
    if high_risk:
        return {
            "approvalId": f"apr-{uuid.uuid4().hex[:12]}",
            "actionName": "Update Shared Course Submission Deadline",
            "summary": "Modify the Friday lab reminder and notify the enrolled lab group.",
            "targetResource": "Academic Calendar -> CS-402 Lab Section B (Shared)",
            "riskLevel": "high",
            "riskReasons": [
                "Would notify other members of the lab group.",
                "Would overwrite an existing milestone.",
                "Notifications cannot be automatically recalled.",
            ],
            "reversible": False,
            "expiresAtMs": stamp + 120000,
            "status": "pending",
        }
    return {
        "approvalId": f"apr-{uuid.uuid4().hex[:12]}",
        "actionName": "Create Personal Study Reminder",
        "summary": "Add a Friday 16:00 IST reminder for the CS-402 Voicebot integration review.",
        "targetResource": "Personal Academic Planner -> Reminders",
        "riskLevel": "medium",
        "riskReasons": [
            "Writes a reminder to your personal planner.",
            "Uses transcript content from this session.",
        ],
        "reversible": True,
        "expiresAtMs": stamp + 120000,
        "status": "pending",
    }


async def run_demo_stream(s: Session) -> None:
    phrases = [
        ("Hello, welcome to Academia AI", 0.95, True),
        ("Today we are learning about artificial...", 0.72, False),
        ("Today we are learning about artificial intelligence", 0.94, True),
        ("Speech recognition converts audio into text", 0.91, True),
        ("Schedule a study reminder for Friday lab review", 0.89, True),
    ]

    update_step(s, "step-capture", "completed")
    update_step(s, "step-transcribe", "in_progress")
    emit_workflow(s)

    for index, (phrase, confidence, final) in enumerate(phrases):
        await asyncio.sleep(0.65)
        if s.audio_state != "running":
            return
        emit(s, transcript_event(
            f"evt-{index + 1:03d}",
            f"chunk-{index + 1:03d}",
            index,
            phrase,
            confidence,
            final,
            index * 800,
            (index + 1) * 800,
        ))

    if s.audio_state != "running":
        return

    update_step(s, "step-transcribe", "completed")
    update_step(s, "step-intent", "completed")
    update_step(s, "step-approval", "awaiting_approval")
    emit_workflow(s)

    approval = make_approval(s.scenario == "high_risk_approval")
    s.approval = approval
    emit(s, {"type": "approval_requested", "approval": approval})


@app.get("/health")
async def health():
    return {"status": "ok", "mode": "mock", "service": "SDE-5 Voice Bot API"}


@app.get("/devices")
async def list_devices():
    return DEVICES


@app.post("/permissions")
async def request_permission(body: dict[str, Any] | None = None):
    requested = (body or {}).get("requestedState", "granted")
    if requested not in ("unknown", "granted", "denied"):
        raise HTTPException(400, "Invalid permission state.")
    return {"permissionState": requested}


@app.get("/context")
async def get_context():
    sources = [dict(item) for item in BASE_CONTEXT]
    if screen_context_enabled:
        sources.append({
            "id": "ctx-screen-capture",
            "title": "Active Screen Context (Opt-In Only)",
            "type": "screen_capture",
            "excerpt": "Screen context sharing was explicitly enabled.",
            "active": True,
            "requiresConsent": True,
            "lastUpdatedMs": now_ms(),
        })
    return sources


@app.patch("/context/screen-sharing")
async def set_screen_sharing(body: dict[str, Any]):
    global screen_context_enabled
    enabled = bool(body.get("enabled", False))
    screen_context_enabled = enabled
    return await get_context()


@app.post("/sessions")
async def start_session(body: StartSessionRequest):
    if body.permissionState != "granted":
        raise HTTPException(403, "Grant microphone permission before starting a session.")
    browser = body.captureMode != "demo"
    devices = ["Browser default microphone"] if browser else [d["name"] for d in DEVICES]
    if body.deviceName not in devices:
        raise HTTPException(400, "Selected audio device is unavailable.")

    session_id = f"session-{uuid.uuid4().hex[:12]}"
    privacy = body.privacySettings or {}
    s = Session(
        session_id=session_id,
        device_name=body.deviceName,
        hybrid=body.captureMode == "hybrid",
        browser=browser,
        vad_active=not browser,
        permission_state=body.permissionState,
        scenario=body.scenario,
        screen_opt_in=bool(privacy.get("screenContextOptIn", False)),
        steps=workflow_steps(),
    )
    sessions[session_id] = s
    if browser:
        s.steps = [dict(s.steps[0], description="Browser microphone, 16 kHz mono PCM",
                        status="in_progress")]
    else:
        s.steps[0]["status"] = "completed"
        s.task = asyncio.create_task(run_demo_stream(s))
    return session_payload(s)


@app.post("/sessions/{session_id}/pause")
async def pause_session(session_id: str):
    s = session_or_404(session_id)
    if s.audio_state != "running":
        raise HTTPException(409, f"Cannot pause session from {s.audio_state} state.")
    s.audio_state = "paused"
    s.paused_at_ms = now_ms()
    s.vad_active = False
    emit(s, {"type": "vad_state", "vadActive": False})
    emit(s, {"type": "session_state", "audioState": "paused"})
    return session_payload(s)


@app.post("/sessions/{session_id}/resume")
async def resume_session(session_id: str):
    s = session_or_404(session_id)
    if s.audio_state != "paused":
        raise HTTPException(409, f"Cannot resume session from {s.audio_state} state.")
    s.audio_state = "running"
    s.paused_at_ms = None
    s.vad_active = not s.browser
    emit(s, {"type": "session_state", "audioState": "running"})
    emit(s, {"type": "vad_state", "vadActive": s.vad_active})
    if not s.browser and (s.task is None or s.task.done()):
        s.task = asyncio.create_task(run_demo_stream(s))
    return session_payload(s)


@app.post("/sessions/{session_id}/stop")
async def stop_session(session_id: str):
    s = session_or_404(session_id)
    if s.audio_state not in ("running", "paused"):
        raise HTTPException(409, f"Cannot stop session from {s.audio_state} state.")
    s.audio_state = "stopped"
    s.stopped_at_ms = now_ms()
    s.connection_state = "disconnected"
    s.vad_active = False
    emit(s, {"type": "vad_state", "vadActive": False})
    emit(s, {"type": "connection_state", "connectionState": "disconnected",
             "reconnectAttempts": s.reconnect_attempts})
    emit(s, {"type": "session_state", "audioState": "stopped"})
    return session_payload(s)


@app.websocket("/sessions/{session_id}/audio")
async def microphone(websocket: WebSocket, session_id: str):
    s = sessions.get(session_id)
    if (not s or not s.browser or s.audio_state != "running"
            or s.audio_socket is not None
            or websocket.headers.get("origin") not in ORIGINS
            or PCM_PROTOCOL not in websocket.scope["subprotocols"]):
        await websocket.close(code=1008)
        return

    # Reserve before awaiting so only one producer can attach.
    s.audio_socket = websocket
    speech = None
    if s.hybrid:
        conversation = Conversation(s, websocket.send_json)
        speech = SpeechStream(session_id, websocket.send_json, conversation)
    controls = {"pause": pause_session, "resume": resume_session, "stop": stop_session}
    try:
        await websocket.accept(subprotocol=PCM_PROTOCOL)
        await websocket.send_json(session_payload(s))
        while s.audio_state != "stopped":
            packet = await websocket.receive()
            if packet["type"] == "websocket.disconnect":
                return
            command = packet.get("text")
            if command in controls:
                if speech and command == "pause":
                    await speech.feed()
                if speech and command == "stop":
                    try:
                        await speech.finish()
                    except asyncio.TimeoutError:
                        await websocket.close(code=1011)
                        return
                try:
                    state = await controls[command](session_id)
                except HTTPException:
                    await websocket.close(code=1008)
                    return
                await websocket.send_json(state)
                continue
            data = packet.get("bytes")
            if s.audio_state != "running" or data is None or len(data) != FRAME_BYTES:
                await websocket.close(code=1008)
                return
            # Capture-only mode counts frames without invoking a provider.
            chunk = AudioChunk(data, s.frames / 50, s.frames, PCM_FORMAT)
            s.frames = chunk.sequence_id + 1
            if speech:
                await speech.feed(chunk)
        await websocket.close()
    except WebSocketDisconnect:
        pass
    finally:
        if speech:
            await speech.close()
        s.audio_socket = None
        if s.audio_state != "stopped":
            await stop_session(session_id)


@app.websocket("/sessions/{session_id}/events")
async def session_events(websocket: WebSocket, session_id: str):
    s = sessions.get(session_id)
    if s is None:
        await websocket.close(code=4404)
        return

    await websocket.accept()
    queue: asyncio.Queue = asyncio.Queue(maxsize=200)
    s.subscribers.add(queue)
    history = list(s.history)

    try:
        await websocket.send_json({
            "type": "workflow_update",
            "steps": [dict(step) for step in s.steps],
        })
        await websocket.send_json({
            "type": "connection_state",
            "connectionState": s.connection_state,
            "reconnectAttempts": s.reconnect_attempts,
        })
        for event in history:
            await websocket.send_json(event)

        while True:
            event = await queue.get()
            await websocket.send_json(event)
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        s.subscribers.discard(queue)


def decide_local_action(session_id, approval_id, decision):
    return ReminderStore().decide(session_id, approval_id, decision)


@app.post("/sessions/{session_id}/approvals/{approval_id}")
async def decide_approval(session_id: str, approval_id: str, body: ApprovalRequest):
    s = session_or_404(session_id)
    approval = s.approval

    if body.decision not in ("approved", "rejected"):
        raise HTTPException(400, "Decision must be approved or rejected.")
    if approval is None or approval["approvalId"] != approval_id:
        raise HTTPException(404, "No matching pending approval was found.")
    if approval["status"] != "pending":
        raise HTTPException(409, "This approval request has already been resolved.")

    if s.hybrid:
        try:
            result = await asyncio.to_thread(
                decide_local_action, session_id, approval_id, body.decision)
        except ValueError:
            raise HTTPException(409, "Approval unavailable or already resolved.") from None
        except (sqlite3.Error, OSError):
            raise HTTPException(503, "Local storage unavailable.") from None
        approval["status"] = result["status"]
        if result["executed"] and s.read_context:
            s.read_context.kind = result["kind"]
            s.read_context.ids = (result["itemId"],)
        return result

    stamp = now_ms()
    if stamp > approval["expiresAtMs"]:
        approval["status"] = "timed_out"
        update_step(s, "step-approval", "timed_out")
        emit_workflow(s)
        raise HTTPException(409, "This approval request has expired.")

    approved = body.decision == "approved"
    approval["status"] = body.decision
    update_step(s, "step-approval", "completed" if approved else "rejected")
    update_step(
        s,
        "step-complete",
        "completed" if approved else "rejected",
        (
            f'Executed "{approval["actionName"]}" after explicit user approval.'
            if approved
            else "Cancelled safely because the user rejected the proposed action."
        ),
    )

    result = {
        "approvalId": approval_id,
        "actionName": approval["actionName"],
        "decision": body.decision,
        "executed": approved,
        "resolvedAtMs": stamp,
        "message": (
            f'Approved and executed "{approval["actionName"]}".'
            if approved
            else f'Rejected "{approval["actionName"]}". No action was executed.'
        ),
    }

    # This is a simulated action log only; no external calendar is modified.
    if approved:
        executed_actions.append(result)

    emit_workflow(s)
    return result


@app.post("/sessions/{session_id}/retry")
async def retry_session(session_id: str):
    s = session_or_404(session_id)
    if s.audio_state == "stopped":
        raise HTTPException(409, "Cannot retry a stopped session.")

    s.connection_state = "connected"
    for step in s.steps:
        if step["status"] in ("failed", "timed_out"):
            step["status"] = "completed"
            step["updatedAtMs"] = now_ms()

    emit(s, {
        "type": "connection_state",
        "connectionState": "connected",
        "reconnectAttempts": s.reconnect_attempts,
        "note": "Recovered after retry.",
    })
    emit_workflow(s)
    return {"status": "recovered"}


@app.get("/actions")
async def action_log():
    return list(executed_actions)
