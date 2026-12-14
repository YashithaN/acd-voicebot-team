"""Uvicorn fixture for Playwright only. Never contact a remote service."""
from pathlib import Path
from tempfile import TemporaryDirectory

from backend import app as api
from backend import assistant
from backend.reminders import ReminderStore
from tests.test_hybrid import simulated_client

folder = TemporaryDirectory()
store = ReminderStore(Path(folder.name) / "browser.sqlite3")
assistant.GroqClient = simulated_client
assistant.ReminderStore = api.ReminderStore = lambda: store
app = api.app


@app.get("/test/count")
def count():
    return len(store.list_items("reminder"))
