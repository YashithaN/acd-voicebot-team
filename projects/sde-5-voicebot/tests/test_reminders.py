from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import pytest

from backend.reminders import ReminderStore
from context_reasoning.groq_client import Proposal


@pytest.fixture
def store(tmp_path):
    return ReminderStore(tmp_path / "actions.sqlite3")


def create(kind="reminder"):
    return Proposal(kind=kind, operation="create", title="Study",
                    due_at=datetime.now(timezone.utc) + timedelta(days=1))


def propose(store, proposal):
    return store.propose("session", proposal)["approvalId"]


def test_persistence_and_approval(store):
    key = propose(store, create())
    assert not store.list_items("reminder")
    with pytest.raises(ValueError):
        store.decide("other", key, "approved")
    store = ReminderStore(store.path)
    assert store.decide("session", key, "approved")["executed"]
    assert [r["event"] for r in store.audit(key)] == ["proposed", "approved", "executed"]
    with pytest.raises(ValueError):
        store.decide("session", key, "approved")
    assert len(ReminderStore(store.path).list_items("reminder")) == 1


@pytest.mark.parametrize("kind", ["reminder", "task"])
def test_mutations_and_stale_approval(store, kind):
    store.decide("session", propose(store, create(kind)), "approved")
    item = store.list_items(kind)[0]
    delete = Proposal(kind=kind, operation="delete", item_id=item["id"])
    old = propose(store, delete)
    update = Proposal(kind=kind, operation="update", item_id=item["id"], title="Review")
    assert not store.decide("session", propose(store, update), "rejected")["executed"]
    assert store.list_items(kind) == [item]
    assert store.decide("session", propose(store, update), "approved")["executed"]
    assert store.list_items(kind)[0]["title"] == "Review"
    assert store.decide("session", old, "approved")["status"] == "failed"
    assert store.decide("session", propose(store, delete), "approved")["executed"]
    assert not store.list_items(kind)


def test_reject_and_expire(store, monkeypatch):
    key = propose(store, create())
    assert store.decide("session", key, "rejected")["status"] == "rejected"
    assert store.audit(key)[-1]["event"] == "rejected"
    with pytest.raises(ValueError):
        store.decide("session", key, "approved")
    key = propose(store, create())
    monkeypatch.setattr("backend.reminders.clock", lambda: 10**15)
    assert store.decide("session", key, "approved")["status"] == "timed_out"
    assert not store.list_items("reminder")


def test_concurrent_duplicate(store):
    key = propose(store, create())

    def approve(_):
        try:
            return store.decide("session", key, "approved")["executed"]
        except ValueError:
            return False

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sum(pool.map(approve, range(2))) == 1
    assert len(store.list_items("reminder")) == 1


def test_invalid_actions(store):
    with pytest.raises(ValueError):
        propose(store, create().model_copy(update={"due_at": datetime.now(timezone.utc)}))
    with pytest.raises(ValueError):
        propose(store, Proposal(operation="delete", kind="reminder", item_id=99))
    with pytest.raises(ValueError):
        Proposal(operation="update", kind="task", item_id=1)
    with pytest.raises(ValueError):
        Proposal(operation="create", kind="task", title="   ")
    assert not store.list_items("task")
