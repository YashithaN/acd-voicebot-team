import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from backend.app import app, sessions, PCM_PROTOCOL, ORIGINS


@pytest.fixture
def client():
    with TestClient(app) as api:
        yield api
    sessions.clear()


def start(client, **overrides):
    params = dict(captureMode="browser", deviceName="Browser default microphone",
                  permissionState="granted")
    return client.post("/sessions", json={**params, **overrides})


def connect(client, sid, protocol=PCM_PROTOCOL, origin=ORIGINS[0]):
    return client.websocket_connect(f"/sessions/{sid}/audio",
                                    headers={"origin": origin}, subprotocols=[protocol])


def test_browser_lifecycle(client):
    sid = start(client).json()["sessionId"]
    with connect(client, sid) as ws:
        assert ws.receive_json()["isMockMode"] is False
        assert sessions[sid].task is None
        with pytest.raises(WebSocketDisconnect), connect(client, sid):
            pass
        for i in range(2):
            ws.send_bytes(bytes(640))
            ws.send_text("pause")
            state = ws.receive_json()
            assert state["audioState"] == "paused" and state["framesReceived"] == i + 1
            ws.send_text("resume")
            assert ws.receive_json()["audioState"] == "running"
            assert sessions[sid].task is None
        ws.send_text("stop")
        assert ws.receive_json()["audioState"] == "stopped"
    with pytest.raises(WebSocketDisconnect), connect(client, sid):
        pass


@pytest.mark.parametrize("packet", [b"", bytes(639), bytes(641), "resume", "other", "paused"])
def test_invalid_frame_or_state_stops_stream(client, packet):
    sid = start(client).json()["sessionId"]
    with connect(client, sid) as ws:
        ws.receive_json()
        if packet == "paused":
            ws.send_text("pause")
            ws.receive_json()
            ws.send_bytes(bytes(640))
        elif isinstance(packet, bytes):
            ws.send_bytes(packet)
        else:
            ws.send_text(packet)
        with pytest.raises(WebSocketDisconnect) as exc:
            ws.receive_json()
        assert exc.value.code == 1008
    assert sessions[sid].frames == 0
    assert sessions[sid].audio_state == "stopped"


def test_handshake_and_disconnect(client):
    assert start(client, permissionState="denied").status_code == 403
    assert start(client, captureMode="unknown").status_code == 422
    assert start(client, deviceName="Mock Microphone").status_code == 400
    sid = start(client).json()["sessionId"]
    demo = start(client, captureMode="demo", deviceName="Mock Microphone").json()
    assert demo["isMockMode"]
    for target in (demo["sessionId"], "missing"):
        with pytest.raises(WebSocketDisconnect), connect(client, target):
            pass
    for kwargs in ({"protocol": "mp3"}, {"origin": "https://invalid.example"}):
        with pytest.raises(WebSocketDisconnect), connect(client, sid, **kwargs):
            pass
    with connect(client, sid) as ws:
        ws.receive_json()
    assert sessions[sid].audio_socket is None
    assert sessions[sid].audio_state == "stopped"
