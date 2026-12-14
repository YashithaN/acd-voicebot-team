"""Local read routing, date filtering and approval isolation."""
import asyncio
from datetime import datetime
import sqlite3
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from backend import assistant
from backend.reminders import ReminderStore
from context_reasoning.groq_client import GroqClient, Proposal
from context_reasoning.item_queries import ReadContext
from context_reasoning.reminder_intent import LOCAL_TIME

NOW = datetime(2098, 12, 31, 15, 30, tzinfo=LOCAL_TIME)


@pytest.fixture
def chat(tmp_path, monkeypatch):
    store = ReminderStore(tmp_path / "voice.sqlite3")
    monkeypatch.setattr(assistant, "ReminderStore", lambda: store)
    for name in ("backend.reminders", "context_reasoning.item_queries", "context_reasoning.groq_client"):
        monkeypatch.setattr(name + ".local_now", lambda: NOW)
    session = SimpleNamespace(session_id="read", approval=None)
    convo = assistant.Conversation(session, AsyncMock())
    convo.client.sdk = Mock()
    convo.client.facts.lookup = Mock(side_effect=AssertionError("unexpected evidence lookup"))

    def ask(text):
        convo.send.reset_mock()
        asyncio.run(convo.reply(SimpleNamespace(event_id="question", segment=SimpleNamespace(text=text))))
        events = [c.args[0] for c in convo.send.await_args_list]
        assert events[0]["type"] == "assistant_reply"
        if len(events) != 1:
            assert text.startswith("Create") and events[1]["type"] == "approval_requested"
        return events[0]["text"]

    yield store, ask, convo
    convo.client.sdk.chat.completions.create.assert_not_called()
    convo.client.facts.lookup.assert_not_called()


def save(store, title, due=None, kind="reminder"):
    p = Proposal(kind=kind, operation="create", title=title, due_at=due)
    key = store.propose("seed", p)["approvalId"]
    return store.decide("seed", key, "approved")["itemId"]


@pytest.mark.parametrize("question,op", [
    ("List my reminders.", "list_reminders"),
    ("Show all my tasks.", "list_tasks"),
    ("What is my next reminder?", "get_reminder"),
    ("Do I have any reminders tomorrow?", "list_reminders"),
    ("Get reminder number two.", "get_reminder"),
    ("Please read my reminders.", "list_reminders"),
])
def test_classification_skips_external_services(chat, question, op):
    _, _, convo = chat
    result = convo.client.answer(question)
    assert result.intent == "READ_REQUEST"
    assert result.read.operation == op and result.proposal is None


def test_no_saved_items_and_missing_target(chat):
    store, ask, convo = chat
    assert ask("List my reminders.") == "No reminders are currently saved."
    assert ask("Show all my tasks.") == "No tasks are currently saved."
    assert "No upcoming" in ask("What is my next reminder?")
    assert "No matching" in ask("Get reminder #99.")
    assert not convo.session.approval
    with sqlite3.connect(store.path) as db:
        assert db.execute("SELECT count(*) FROM audit").fetchone() == (0,)


def test_dates_are_local_next_is_earliest_future_and_tasks_separate(chat):
    store, ask, convo = chat
    save(store, "Later", "2099-01-01T18:30:00Z")
    save(store, "Earlier", "2098-12-31T08:00:00Z")
    save(store, "Midnight", "2098-12-31T18:30:00Z")
    save(store, "Read chapter", kind="task")
    result = ask("List my reminders.")
    assert all(title in result for title in ("Later", "Earlier", "Midnight"))
    assert "Read chapter" not in result and "overdue" in result
    upcoming = ask("What is my next reminder?")
    assert "Midnight" in upcoming and "2099-01-01 at 12:00 AM IST" in upcoming
    assert "scheduled" in upcoming and "Earlier" not in upcoming and "Later" not in upcoming
    assert ask("Do I have any reminders tomorrow?") == upcoming
    assert ask("What about tomorrow?") == upcoming
    assert ask("Which ones are due tomorrow?") == upcoming
    tasks = ask("Show all my tasks.")
    assert "Read chapter" in tasks and "unscheduled" in tasks and "Midnight" not in tasks
    assert "No tasks" in ask("What about tomorrow?")
    assert not convo.client.history and convo.session.approval is None


def test_approved_create_then_list_and_follow_up_refresh(chat):
    store, ask, convo = chat
    ask("Create a reminder called Team review for tomorrow at 10 AM.")
    pending = convo.session.approval
    key = pending["approvalId"]
    assert "No reminders" in ask("List my reminders.")
    assert convo.session.approval == pending
    result = store.decide("read", key, "approved")
    target = result["itemId"]
    assert "Team review" in ask("List my reminders.")
    assert "10:00 AM IST" in ask("When is it due?")
    assert "Team review" in ask(f"Show reminder #{target}")
    assert "Team review" in ask("Get my reminder called Team review")
    edit = Proposal(operation="update", kind="reminder", item_id=target, title="Changed")
    edit_id = store.propose("read", edit)["approvalId"]
    assert "Team review" in ask("Show it again")
    store.decide("read", edit_id, "approved")
    assert "Changed" in ask("When is it due?")
    delete = Proposal(operation="delete", kind="reminder", item_id=target)
    delete_id = store.propose("read", delete)["approvalId"]
    assert "Changed" in ask("When is it due?")
    store.decide("read", delete_id, "approved")
    assert "No matching" in ask("When is it due?")
    assert "No reminders" in ask("List my reminders.")


def test_ambiguity_and_references_are_session_scoped(chat):
    store, ask, _ = chat
    save(store, "First title", "2099-01-01T09:00:00+05:30")
    save(store, "Second title", "2099-01-01T10:00:00+05:30")
    ask("List my reminders.")
    assert "Which reminder" in ask("When is it due?")
    assert "Second title" in ask("Show me the second one.")
    assert ReadContext().parse("When is it due?") is None


def test_storage_failure_is_not_an_empty_list(chat, monkeypatch):
    store, ask, _ = chat
    monkeypatch.setattr(store, "query_items", Mock(side_effect=sqlite3.OperationalError("private path")))
    text = ask("List my reminders.")
    assert "couldn't read" in text and "private path" not in text
    assert "currently saved" not in text


def test_read_intents_do_not_replace_mutations_or_facts():
    context = ReadContext()
    for text in ("Delete reminder #3", "Update task #5", "Create a reminder called Quiz tomorrow at 4 PM",
                 "What about the 2023 cricket World Cup?"):
        assert context.parse(text) is None
    assert GroqClient().answer("Who won the 2023 World Cup?").mode == "retrieval"
