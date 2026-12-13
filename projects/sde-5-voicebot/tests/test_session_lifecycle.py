"""Comprehensive tests for W5 Batch 2 session lifecycle, expiry, idempotency, and concurrency."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
import pytest

from backend.config import AppSettings
from backend.errors import BackendError, NormalizedErrorCode
from backend.gateways import GatewayRegistry
from backend.main import create_app
from backend.middleware import CORRELATION_ID_HEADER, REQUEST_ID_HEADER
from backend.repository import InMemorySessionRepository
from backend.session_models import SessionState
from backend.sessions import SessionManager


class FakeClock:
    """Deterministic timezone-aware UTC clock for expiry and timestamp tests."""

    def __init__(self, start: datetime | None = None) -> None:
        self.current = start or datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)

    def now(self) -> datetime:
        return self.current

    def advance(self, seconds: int) -> datetime:
        self.current = self.current + timedelta(seconds=seconds)
        return self.current


def _make_manager(
    *,
    ttl_seconds: int = 60,
    clock: FakeClock | None = None,
    on_stop_cleanup=None,
) -> tuple[SessionManager, InMemorySessionRepository, FakeClock]:
    fake_clock = clock or FakeClock()
    settings = AppSettings(
        environment="test",
        mock_mode=True,
        session_ttl_seconds=ttl_seconds,
    )
    repo = InMemorySessionRepository()
    manager = SessionManager(
        settings=settings,
        repository=repo,
        gateways=GatewayRegistry(),
        clock=fake_clock.now,
        on_stop_cleanup=on_stop_cleanup,
    )
    return manager, repo, fake_clock


# --- A. Creation ---


def test_session_creation_initial_state_timestamps_and_unique_ids() -> None:
    manager, repo, clock = _make_manager(ttl_seconds=120)

    first, replay1 = manager.create_session(correlation_id="corr-create-1")
    clock.advance(5)
    second, replay2 = manager.create_session(correlation_id="corr-create-2")

    assert replay1 is False
    assert replay2 is False
    assert first.session_id != second.session_id
    assert first.state == SessionState.CREATED
    assert first.version == 1
    assert first.correlation_id == "corr-create-1"
    assert first.created_at.tzinfo == timezone.utc
    assert first.updated_at == first.created_at
    assert first.expires_at == first.created_at + timedelta(seconds=120)
    assert repo.count() == 2


# --- B. Legal transitions ---


def test_legal_transitions_active_pause_resume_stopping_completed() -> None:
    manager, _, clock = _make_manager()
    created, _ = manager.create_session(correlation_id="corr-legal")

    clock.advance(1)
    active, _ = manager.start_session(created.session_id)
    assert active.state == SessionState.ACTIVE
    assert active.version == 2

    clock.advance(1)
    paused, _ = manager.pause_session(created.session_id)
    assert paused.state == SessionState.PAUSED
    assert paused.version == 3

    clock.advance(1)
    resumed, _ = manager.resume_session(created.session_id)
    assert resumed.state == SessionState.ACTIVE
    assert resumed.version == 4

    clock.advance(1)
    stopping, _ = manager.begin_stop(created.session_id)
    assert stopping.state == SessionState.STOPPING
    assert stopping.version == 5

    clock.advance(1)
    completed, _ = manager.complete_stop(created.session_id)
    assert completed.state == SessionState.COMPLETED
    assert completed.version == 6


def test_paused_to_stopping_to_completed() -> None:
    manager, _, _ = _make_manager()
    created, _ = manager.create_session(correlation_id="corr-pause-stop")
    manager.start_session(created.session_id)
    manager.pause_session(created.session_id)

    stopping, _ = manager.begin_stop(created.session_id)
    assert stopping.state == SessionState.STOPPING

    completed, _ = manager.complete_stop(created.session_id)
    assert completed.state == SessionState.COMPLETED


# --- C. Failure and expiry ---


def test_failure_transitions_and_stop_cleanup_failure() -> None:
    manager, _, _ = _make_manager()
    s1, _ = manager.create_session(correlation_id="corr-fail-1")
    failed = manager.fail_session(s1.session_id, failure_code="PROVIDER_ERROR")
    assert failed.state == SessionState.FAILED
    assert failed.failure_code == "PROVIDER_ERROR"

    def broken_cleanup(_record) -> None:
        raise RuntimeError("Sensitive internal teardown crash")

    failing_mgr, _, _ = _make_manager(on_stop_cleanup=broken_cleanup)
    s2, _ = failing_mgr.create_session(correlation_id="corr-fail-2")
    failing_mgr.start_session(s2.session_id)

    with pytest.raises(BackendError) as err:
        failing_mgr.stop_session(s2.session_id)
    assert err.value.code == NormalizedErrorCode.INTERNAL_ERROR
    assert "Sensitive internal" not in err.value.message_safe_for_user

    stored = failing_mgr.get_session(s2.session_id)
    assert stored.state == SessionState.FAILED


def test_expiry_enforcement_in_repository_and_manager() -> None:
    manager, repo, clock = _make_manager(ttl_seconds=30)
    session, _ = manager.create_session(correlation_id="corr-exp-1")
    manager.start_session(session.session_id)
    manager.pause_session(session.session_id)

    clock.advance(31)

    # Repository itself enforces expiry consistently when queried with current clock.
    repo_record = repo.get(session.session_id, now=clock.now())
    assert repo_record is not None
    assert repo_record.state == SessionState.EXPIRED

    # Expired session cannot resume, start, pause, or stop.
    for fn in (
        manager.resume_session,
        manager.start_session,
        manager.pause_session,
        manager.stop_session,
    ):
        with pytest.raises(BackendError) as err:
            fn(session.session_id)
        assert err.value.code == NormalizedErrorCode.INVALID_INPUT
        assert err.value.status_code == 409
        assert err.value.details_redacted["current_state"] == "expired"


def test_terminal_states_cannot_reactivate() -> None:
    manager, _, clock = _make_manager(ttl_seconds=20)

    s_completed, _ = manager.create_session(correlation_id="corr-t1")
    manager.start_session(s_completed.session_id)
    manager.stop_session(s_completed.session_id)

    s_failed, _ = manager.create_session(correlation_id="corr-t2")
    manager.fail_session(s_failed.session_id)

    s_expired, _ = manager.create_session(correlation_id="corr-t3")
    clock.advance(25)

    for sid in (s_completed.session_id, s_failed.session_id, s_expired.session_id):
        for target in (SessionState.ACTIVE, SessionState.PAUSED):
            with pytest.raises(BackendError) as err:
                manager.transition_state(sid, target)
            assert err.value.status_code == 409
            assert err.value.code == NormalizedErrorCode.INVALID_INPUT


# --- D. Illegal transitions ---


def test_illegal_transitions_rejected() -> None:
    manager, _, clock = _make_manager(ttl_seconds=30)

    s_created, _ = manager.create_session(correlation_id="corr-ill-1")
    with pytest.raises(BackendError):
        manager.pause_session(s_created.session_id)  # created -> paused
    with pytest.raises(BackendError):
        manager.resume_session(s_created.session_id)  # created -> resume
    with pytest.raises(BackendError):
        manager.transition_state(s_created.session_id, SessionState.COMPLETED)

    manager.start_session(s_created.session_id)
    with pytest.raises(BackendError):
        manager.transition_state(s_created.session_id, SessionState.COMPLETED)  # active -> completed

    manager.pause_session(s_created.session_id)
    with pytest.raises(BackendError):
        manager.start_session(s_created.session_id)  # paused -> start
    with pytest.raises(BackendError):
        manager.transition_state(s_created.session_id, SessionState.COMPLETED)  # paused -> completed

    manager.stop_session(s_created.session_id)
    with pytest.raises(BackendError):
        manager.start_session(s_created.session_id)  # completed -> active

    s_failed, _ = manager.create_session(correlation_id="corr-ill-2")
    manager.fail_session(s_failed.session_id)
    with pytest.raises(BackendError):
        manager.start_session(s_failed.session_id)  # failed -> active

    s_exp, _ = manager.create_session(correlation_id="corr-ill-3")
    clock.advance(40)
    with pytest.raises(BackendError):
        manager.start_session(s_exp.session_id)  # expired -> active


# --- E. Idempotency ---


def test_idempotent_lifecycle_commands_and_single_stop_cleanup() -> None:
    cleanup_calls = 0

    def counting_cleanup(_record) -> None:
        nonlocal cleanup_calls
        cleanup_calls += 1

    manager, _, _ = _make_manager(on_stop_cleanup=counting_cleanup)
    created, _ = manager.create_session(correlation_id="corr-idem")

    # Repeated start
    s1, rep1 = manager.start_session(created.session_id)
    s2, rep2 = manager.start_session(created.session_id)
    assert rep1 is False
    assert rep2 is True
    assert s1.version == s2.version == 2

    # Repeated pause
    p1, prep1 = manager.pause_session(created.session_id)
    p2, prep2 = manager.pause_session(created.session_id)
    assert prep1 is False
    assert prep2 is True
    assert p1.version == p2.version == 3

    # Repeated resume
    r1, rrep1 = manager.resume_session(created.session_id)
    r2, rrep2 = manager.resume_session(created.session_id)
    assert rrep1 is False
    assert rrep2 is True
    assert r1.version == r2.version == 4

    # Repeated stop
    st1, srep1 = manager.stop_session(created.session_id)
    st2, srep2 = manager.stop_session(created.session_id)
    assert srep1 is False
    assert srep2 is True
    assert st1.state == SessionState.COMPLETED
    assert st1.version == st2.version == 6  # active(4) -> stopping(5) -> completed(6)
    assert cleanup_calls == 1


# --- F. API behavior ---


def test_session_api_endpoints_and_error_envelopes() -> None:
    clock = FakeClock()
    app = create_app(
        settings=AppSettings(environment="test", mock_mode=True, session_ttl_seconds=60),
        clock=clock.now,
    )

    with TestClient(app) as client:
        # Creation
        create_resp = client.post(
            "/sessions",
            json={},
            headers={
                CORRELATION_ID_HEADER: "corr-api-1",
                "Idempotency-Key": "create-key-1",
            },
        )
        assert create_resp.status_code == 201
        created = create_resp.json()
        sid = created["session_id"]
        assert created["state"] == "created"
        assert created["version"] == 1
        assert created["correlation_id"] == "corr-api-1"
        assert create_resp.headers[CORRELATION_ID_HEADER] == "corr-api-1"
        assert create_resp.headers[REQUEST_ID_HEADER].startswith("req-")

        # Idempotent create replay
        replay_resp = client.post(
            "/sessions",
            json={},
            headers={"Idempotency-Key": "create-key-1"},
        )
        assert replay_resp.status_code == 200
        assert replay_resp.json()["session_id"] == sid
        assert replay_resp.json()["idempotent_replay"] is True

        # Mismatched idempotency key payload
        mismatch_resp = client.post(
            "/sessions",
            json={"ttl_seconds": 120},
            headers={"Idempotency-Key": "create-key-1"},
        )
        assert mismatch_resp.status_code == 409
        assert mismatch_resp.json()["code"] == "INVALID_INPUT"

        # Get existing & unknown session
        get_resp = client.get(
            f"/sessions/{sid}",
            headers={CORRELATION_ID_HEADER: "corr-api-get"},
        )
        assert get_resp.status_code == 200
        assert get_resp.json()["session_id"] == sid
        assert get_resp.headers[CORRELATION_ID_HEADER] == "corr-api-get"

        unknown_resp = client.get(
            "/sessions/sess-does-not-exist",
            headers={CORRELATION_ID_HEADER: "corr-api-404"},
        )
        assert unknown_resp.status_code == 404
        unknown_body = unknown_resp.json()
        assert unknown_body["code"] == "INVALID_INPUT"
        assert unknown_body["message"] == unknown_body["message_safe_for_user"]
        assert unknown_body["retryable"] is False
        assert unknown_body["correlation_id"] == "corr-api-404"

        # Illegal pause before start
        bad_pause = client.post(
            f"/sessions/{sid}/pause",
            headers={CORRELATION_ID_HEADER: "corr-api-bad"},
        )
        assert bad_pause.status_code == 409
        bad_body = bad_pause.json()
        assert bad_body["code"] == "INVALID_INPUT"
        assert bad_body["correlation_id"] == "corr-api-bad"
        assert bad_body["details_redacted"]["current_state"] == "created"

        # Full legal API lifecycle: start -> pause -> resume -> stop
        r_start = client.post(f"/sessions/{sid}/start")
        assert r_start.status_code == 200
        assert r_start.json()["state"] == "active"

        r_pause = client.post(f"/sessions/{sid}/pause")
        assert r_pause.status_code == 200
        assert r_pause.json()["state"] == "paused"

        r_resume = client.post(f"/sessions/{sid}/resume")
        assert r_resume.status_code == 200
        assert r_resume.json()["state"] == "active"

        r_stop = client.post(f"/sessions/{sid}/stop")
        assert r_stop.status_code == 200
        assert r_stop.json()["state"] == "completed"

        # Repeat stop via API
        r_stop2 = client.post(f"/sessions/{sid}/stop")
        assert r_stop2.status_code == 200
        assert r_stop2.json()["idempotent_replay"] is True
        assert r_stop2.json()["version"] == r_stop.json()["version"]


def test_api_expiry_blocks_resume() -> None:
    clock = FakeClock()
    app = create_app(
        settings=AppSettings(environment="test", mock_mode=True, session_ttl_seconds=15),
        clock=clock.now,
    )

    with TestClient(app) as client:
        sid = client.post("/sessions").json()["session_id"]
        assert client.post(f"/sessions/{sid}/start").json()["state"] == "active"
        assert client.post(f"/sessions/{sid}/pause").json()["state"] == "paused"

        clock.advance(20)

        get_expired = client.get(f"/sessions/{sid}")
        assert get_expired.status_code == 200
        assert get_expired.json()["state"] == "expired"

        resume_expired = client.post(f"/sessions/{sid}/resume")
        assert resume_expired.status_code == 409
        assert resume_expired.json()["code"] == "INVALID_INPUT"
        assert resume_expired.json()["details_redacted"]["current_state"] == "expired"


# --- G. Concurrency & Repository Safety ---


def test_concurrent_conflicting_commands_on_same_session() -> None:
    manager, _, _ = _make_manager()
    created, _ = manager.create_session(correlation_id="corr-conc-1")
    manager.start_session(created.session_id)

    def run_pause(_idx: int):
        try:
            return ("paused", manager.pause_session(created.session_id)[0].state.value)
        except BackendError as exc:
            return ("rejected", exc.status_code)

    def run_stop(_idx: int):
        try:
            return ("stopped", manager.stop_session(created.session_id)[0].state.value)
        except BackendError as exc:
            return ("rejected", exc.status_code)

    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = [
            pool.submit(run_pause if i % 2 == 0 else run_stop, i)
            for i in range(16)
        ]
        results = [f.result() for f in futures]

    final_record = manager.get_session(created.session_id)
    assert final_record.state == SessionState.COMPLETED
    assert final_record.version >= 4
    assert all(kind in {"paused", "stopped", "rejected"} for kind, _ in results)


def test_concurrent_independent_sessions_isolated() -> None:
    manager, repo, _ = _make_manager()

    def lifecycle_worker(idx: int) -> tuple[str, int, str]:
        rec, _ = manager.create_session(correlation_id=f"corr-ind-{idx}")
        manager.start_session(rec.session_id)
        if idx % 2 == 0:
            manager.pause_session(rec.session_id)
            manager.resume_session(rec.session_id)
        done, _ = manager.stop_session(rec.session_id)
        return done.session_id, done.version, done.state.value

    with ThreadPoolExecutor(max_workers=10) as pool:
        outcomes = list(pool.map(lifecycle_worker, range(12)))

    assert repo.count() == 12
    assert len({sid for sid, _, _ in outcomes}) == 12
    for idx, (_sid, version, state) in enumerate(outcomes):
        assert state == "completed"
        expected_version = 6 if idx % 2 == 0 else 4
        assert version == expected_version


def test_repository_copy_isolation_and_version_conflict() -> None:
    manager, repo, _ = _make_manager()
    rec, _ = manager.create_session(correlation_id="corr-repo-1")

    # Mutating caller copy does not affect stored record.
    rec.state = SessionState.FAILED
    stored = repo.get(rec.session_id)
    assert stored is not None
    assert stored.state == SessionState.CREATED

    # Stale expected_version update is rejected.
    manager.start_session(rec.session_id)  # advances stored version to 2
    stale_update = stored.model_copy(update={"state": SessionState.PAUSED, "version": 2})
    with pytest.raises(BackendError) as err:
        repo.update_if_version(stale_update, expected_version=1)
    assert err.value.status_code == 409
    assert err.value.retryable is True
