"""Local storage. Mutations are only reachable through a pending approval."""
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
import re
import sqlite3
import time
from uuid import uuid4

from context_reasoning.groq_client import Proposal
from context_reasoning.item_queries import ItemQuery
from context_reasoning.reminder_intent import LOCAL_TIME, local_now

DB = Path(__file__).resolve().parent / "data" / "voicebot.sqlite3"
SCHEMA = """
CREATE TABLE IF NOT EXISTS items(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL CHECK(kind IN ('task','reminder')),
    title TEXT NOT NULL, due_at TEXT, version INTEGER NOT NULL DEFAULT 1,
    CHECK(kind='task' OR due_at IS NOT NULL)
);
CREATE TABLE IF NOT EXISTS actions(
    id TEXT PRIMARY KEY, session TEXT NOT NULL, payload TEXT NOT NULL,
    expected_version INTEGER, expires INTEGER NOT NULL,
    state TEXT NOT NULL DEFAULT 'pending', item_id INTEGER
);
CREATE TABLE IF NOT EXISTS audit(
    sequence INTEGER PRIMARY KEY, action_id TEXT NOT NULL REFERENCES actions(id),
    event TEXT NOT NULL, at_ms INTEGER NOT NULL, item_id INTEGER
);
"""


def clock():
    return time.time_ns() // 1_000_000


class ReminderStore:
    def __init__(self, path=DB):
        self.path = Path(path)
        self.path.parent.mkdir(exist_ok=True, parents=True)
        if not self.path.exists() or not self.path.stat().st_size:
            with self.transaction() as db:
                db.executescript(SCHEMA)

    @contextmanager
    def transaction(self):
        db = sqlite3.connect(self.path, timeout=5)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA foreign_keys=ON")
            with db:
                db.execute("BEGIN IMMEDIATE")
                yield db
        finally:
            db.close()

    def list_items(self, kind):
        if kind not in ("task", "reminder"):
            raise ValueError("Unknown item category")
        with self.transaction() as db:
            return [dict(row) for row in db.execute(
                "SELECT id,kind,title,due_at FROM items WHERE kind=? ORDER BY id", (kind,))]

    def query_items(self, query: ItemQuery):
        """Select only saved items. Compare instants, not ISO strings with mixed offsets."""
        now = local_now()
        rows = []
        sql = "SELECT id,kind,title,due_at FROM items WHERE kind=?"
        args = [query.kind]
        if query.item_id is not None:
            sql += " AND id=?"
            args.append(query.item_id)
        with closing(sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            db.row_factory = sqlite3.Row
            for row in db.execute(sql, args):
                if query.title and " ".join(re.findall(r"\w+", row["title"].casefold())) != query.title:
                    continue
                due = datetime.fromisoformat(row["due_at"]) if row["due_at"] else None
                if due:
                    if due.tzinfo is None:
                        raise ValueError("Missing due time offset")
                    due = due.astimezone(LOCAL_TIME)
                if query.day and (not due or due.date() != query.day):
                    continue
                if query.upcoming and (not due or due < now):
                    continue
                status = "unscheduled" if not due else "overdue" if due < now else "scheduled"
                rows.append(dict(row, due_at=due, status=status))
        last = datetime.max.replace(tzinfo=LOCAL_TIME)
        rows.sort(key=lambda row: (row["due_at"] or last, row["id"]))
        return rows[:1] if query.upcoming else rows

    def audit(self, action_id):
        with self.transaction() as db:
            return [dict(row) for row in db.execute(
                "SELECT * FROM audit WHERE action_id=? ORDER BY sequence", (action_id,))]

    @staticmethod
    def _record(db, key, event, target):
        db.execute("INSERT INTO audit(action_id,event,at_ms,item_id) VALUES(?,?,?,?)",
                   (key, event, clock(), target))

    def propose(self, session, proposal):
        p = Proposal.model_validate(proposal.model_dump())
        if p.operation == "list":
            raise ValueError("Listing requires no approval")
        if p.due_at and p.due_at <= datetime.now(timezone.utc):
            raise ValueError("Choose a future date and time")
        key, expires = uuid4().hex, clock() + 120000
        with self.transaction() as db:
            old = db.execute("SELECT * FROM items WHERE id=? AND kind=?",
                             (p.item_id, p.kind)).fetchone()
            if p.item_id and not old:
                raise ValueError("Item not found")
            db.execute("""INSERT INTO actions(id,session,payload,expected_version,expires,item_id)
                          VALUES(?,?,?,?,?,?)""",
                       (key, session, p.model_dump_json(), old["version"] if old else None,
                        expires, p.item_id))
            self._record(db, key, "proposed", p.item_id)
        summary = []
        if old:
            summary.append(f"Current #{p.item_id}: {old['title']} ({old['due_at'] or 'no due date'})")
        if p.title:
            summary.append("New title: " + p.title)
        if p.due_at:
            summary.append("Due: " + p.due_at.isoformat())
        deleting = p.operation == "delete"
        return dict(approvalId=key, actionName=f"{p.operation.title()} {p.kind}",
                    targetResource="Local SQLite database", summary=" | ".join(summary),
                    riskLevel="high" if deleting else "low", reversible=not deleting,
                    riskReasons=["This changes your local data. Check the item and time."],
                    status="pending", expiresAtMs=expires)

    def decide(self, session, key, decision):
        if decision not in ("approved", "rejected"):
            raise ValueError("Invalid decision")
        with self.transaction() as db:
            action = db.execute("SELECT * FROM actions WHERE session=? AND id=?",
                                (session, key)).fetchone()
            if not action or action["state"] != "pending":
                raise ValueError("Unknown or resolved approval")
            p = Proposal.model_validate_json(action["payload"])
            target = p.item_id
            now = clock()
            if now >= action["expires"]:
                state, message = "timed_out", "Approval expired. No changes made."
            elif decision == "rejected":
                state, message = "rejected", "Request rejected. No changes made."
            else:
                self._record(db, key, "approved", target)
                if p.due_at and p.due_at <= datetime.now(timezone.utc):
                    state, message = "failed", "The requested time has passed."
                else:
                    try:
                        target = self._apply(db, p, action["expected_version"])
                        state = "executed"
                        message = f"{p.kind.title()} #{target} {p.operation}d."
                    except (ValueError, sqlite3.IntegrityError):
                        state, message = "failed", "Item changed. Please request a new proposal."
            db.execute("UPDATE actions SET state=?,item_id=? WHERE id=?", (state, target, key))
            self._record(db, key, state, target)
        return dict(approvalId=key, actionName=f"{p.operation.title()} {p.kind}",
                    decision=decision, executed=state == "executed", status=state,
                    itemId=target, kind=p.kind,
                    resolvedAtMs=now, message=message)

    @staticmethod
    def _apply(db, p, version):
        due = p.due_at.isoformat() if p.due_at else None
        if p.operation == "create":
            return db.execute("INSERT INTO items(kind,title,due_at) VALUES(?,?,?)",
                              (p.kind, p.title, due)).lastrowid
        args = (p.item_id, p.kind, version)
        if p.operation == "delete":
            cur = db.execute("DELETE FROM items WHERE id=? AND kind=? AND version=?", args)
        elif p.operation == "update":
            cur = db.execute("""UPDATE items SET title=coalesce(?,title), due_at=coalesce(?,due_at),
                                version=version+1 WHERE id=? AND kind=? AND version=?""",
                             (p.title, due, *args))
        else:
            raise ValueError("Unsupported operation")
        if cur.rowcount != 1:
            raise ValueError("Stale approval")
        return p.item_id
