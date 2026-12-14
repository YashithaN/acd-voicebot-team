"""One conversation per microphone connection. Only the API can approve actions."""
import asyncio
import sqlite3
import time

from context_reasoning.groq_client import GroqClient
from context_reasoning.llm_adapter import LLMAdapterError
from .reminders import ReminderStore


class Conversation:
    def __init__(self, session, send):
        self.client = GroqClient()
        self.session = session
        session.read_context = self.client.read_context
        self.send = send

    async def reply(self, event):
        session = self.session
        key = "reply-" + event.event_id
        approval = None
        try:
            result = await asyncio.to_thread(self.client.answer, event.segment.text)
            text = result.answer
            if result.mode == "retrieval":
                # A verified answer or abstention can never reach the action repository.
                sources = [source.model_dump() for source in result.sources]
                await self.send({"type": "assistant_reply", "id": key, "text": text,
                                 "sources": sources})
                return
            if result.read:
                try:
                    text = result.read.clarification or await asyncio.to_thread(self._read, result.read)
                except (sqlite3.Error, OSError, ValueError, OverflowError):
                    text = "I couldn't read your saved items. Please check local storage and try again."
            elif result.proposal:
                proposal = result.proposal
                old = session.approval
                if old and old["status"] == "pending" and old["expiresAtMs"] > time.time() * 1000:
                    text = "Please resolve your pending approval first."
                else:
                    approval = await asyncio.to_thread(self._propose, proposal)
                    session.approval = approval
                    text += " Review the details before approving. No changes have been made."
        except LLMAdapterError as error:
            text = str(error)
        except (ValueError, sqlite3.Error, OSError):
            text = "Check the item, date and time or local storage. No changes were made."
        except Exception:
            text = "The assistant could not complete this request."
        await self.send({"type": "assistant_reply", "id": key, "text": text})
        if approval:
            await self.send({"type": "approval_requested", "approval": approval})

    def _read(self, query):
        rows = ReminderStore().query_items(query)
        context = self.client.read_context
        context.kind = query.kind
        context.ids = tuple(row["id"] for row in rows)
        noun = query.kind
        if not rows:
            if query.item_id is not None or query.title:
                return f"No matching {noun} was found."
            if query.day:
                return f"No {noun}s are scheduled for {query.day.isoformat()}."
            if query.upcoming:
                return f"No upcoming {noun}s are scheduled."
            return f"No {noun}s are currently saved."
        lines = []
        if query.title and len(rows) > 1:
            lines.append(f"Multiple {noun}s have that title. Which ID do you mean?")
        for row in rows:
            due = row["due_at"]
            when = due.strftime("%Y-%m-%d at %I:%M %p IST") if due else "no due date"
            lines.append(f"{noun.title()} #{row['id']}, {row['title']}, {when}, {row['status']}.")
        return " ".join(lines)

    def _propose(self, proposal):
        return ReminderStore().propose(self.session.session_id, proposal)
