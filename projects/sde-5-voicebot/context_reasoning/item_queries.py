"""Local, read-only intents. Keep references, never cached record contents."""
from dataclasses import dataclass
from datetime import date, timedelta
import re
from typing import Literal

from .reminder_intent import local_now

Kind = Literal["reminder", "task"]


@dataclass(frozen=True)
class ItemQuery:
    operation: Literal["list_reminders", "get_reminder", "list_tasks"]
    day: date | None = None
    item_id: int | None = None
    title: str | None = None
    upcoming: bool = False
    clarification: str | None = None

    @property
    def kind(self) -> Kind:
        return "task" if self.operation == "list_tasks" else "reminder"


_READ = re.compile(
    r"^(?:list|show|display|get|find|give|read|tell|check|fetch|retrieve|view|"
    r"what|when|which|how many|do i have|have i got|are there|is there|"
    r"any|all|my|next|reminders?|tasks?|to do list|today|tomorrow)\b")
_ITEM = re.compile(r"\b(reminders?|tasks?|to do list|todos?)\b")
_FOLLOW = re.compile(
    r"^(?:(?:what|how) about |and |for )?(?:today|tomorrow)|"
    r"(?:show|list|read|repeat)(?: me)? (?:it|them|those|that one|the list)(?: again)?|"
    r"(?:what time is|when is|what is the status of|what s the status of) (?:it|that|that one)(?: due| scheduled for)?|"
    r"(?:what is |what s |show me |tell me about )?(?:the )?(?:next|first|second|third|last) one|"
    r"(?:which ones|what)(?: are| is) due(?: today| tomorrow)?|"
    r"(?:what is|what s) next|how many(?: are there)?")
_ORDINAL = {"first": 0, "second": 1, "third": 2, "last": -1}
_NUMBERS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
            "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}


@dataclass
class ReadContext:
    kind: Kind | None = None
    ids: tuple[int, ...] = ()

    def parse(self, text: str) -> ItemQuery | None:
        q = " ".join(re.findall(r"\w+", text.casefold().replace("to-do", "to do")))
        q = re.sub(r"^(?:(?:please|can you|could you|would you|will you|i want to|i d like to) )+", "", q)
        item = _ITEM.search(q)
        follow = self.kind is not None and _FOLLOW.fullmatch(q)
        if not follow:
            if not item or not _READ.match(q):
                return None
            # Named creations and edits belong to the existing approval route.
            if re.match(r"^(?:a )?reminder (?:called|named|titled) .+ (?:today|tomorrow) at ", q):
                return None
            if re.match(r"^(?:what (?:is|are) (?:a |an )?|how many )reminders? (?:in|does|can)\b", q):
                return None
        kind = self.kind if follow else ("reminder" if item[1].startswith("reminder") else "task")
        operation = "list_tasks" if kind == "task" else "list_reminders"

        def clarify():
            return ItemQuery(operation, clarification=(
                f"Which {kind} do you mean? Please specify an ID, today, tomorrow or the full list."))

        if re.search(r"\b(?:delete|remove|reschedule|cancel|update|edit|create|add)\b", q):
            return clarify()
        if re.search(r"\breminders?\b", q) and re.search(r"\btasks?\b", q):
            return clarify()
        if re.search(r"\b(?:yesterday|week|month|monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b", q):
            return clarify()
        if ({"tomorrow", "today"} <= set(q.split())) or re.search(r"\b\d{4} \d{1,2} \d{1,2}\b", q):
            return clarify()
        day = None
        if re.search(r"\b(?:today|tomorrow)\b", q):
            day = local_now().date() + timedelta(days=int("tomorrow" in q))
        item_id = title = None
        specific = re.search(r"\b(?:reminder|task)(?: (?:number|id))? (\d+|one|two|three|four|five|six|seven|eight|nine|ten)\b", q)
        named = re.search(r"\b(?:reminder|task) (?:named|called|titled|about|for) (.+)$", q)
        ordinal = re.search(r"\b(first|second|third|last) (?:one|reminder|task)\b", q)
        if specific:
            number = specific[1]
            if len(number) > 10:
                return clarify()
            item_id = int(number) if number.isdigit() else _NUMBERS[number]
        elif named and not day:
            title = named[1]
        elif ordinal or (follow and re.search(r"\b(it|that)\b", q)):
            if kind != self.kind or not self.ids:
                return clarify()
            if not ordinal and len(self.ids) != 1:
                return clarify()
            index = _ORDINAL[ordinal[1]] if ordinal else 0
            if index >= len(self.ids):
                return clarify()
            item_id = self.ids[index]
        upcoming = bool(re.search(r"\bnext\b", q))
        if kind == "reminder" and (item_id is not None or title or upcoming):
            operation = "get_reminder"
        return ItemQuery(operation, day=day, item_id=item_id, title=title, upcoming=upcoming)
