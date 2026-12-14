"""Local parsing for explicit reminder requests. No model, retrieval or storage."""
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
import re

LOCAL_TIME = timezone(timedelta(hours=5, minutes=30))
CLARIFY = ("What title, day and time should I use? Please repeat the full reminder "
           "with AM or PM, for example, Create a reminder called Study for tomorrow at 9 AM.")


class AmbiguousReminder(ValueError):
    """A recognized command lacks a single unambiguous schedule."""


@dataclass(frozen=True)
class Reminder:
    title: str
    due_at: datetime


_PREFIX = re.compile(
    r"^(?:(?:please|can you|could you|would you|i want to|i need to|i need)[ ,]+)*"
    r"(?:(?:create|add|schedule|set|make)\s+(?:me\s+)?(?:(?:a|an|the|my)\s+)?"
    r"(?:new\s+)?reminder\b|remind me\b)[ ,:]*", re.I)
# The start of a voice turn may lose syllables while the microphone opens.
# Only recover a clipped noun at the very start of a named reminder. Never
# rewrite embedded text, a question, a negation or an explicit edit/delete.
_NAMED_FRAGMENT = re.compile(
    r"^(?:a\s+)?(?:c(?:r(?:e(?:a(?:te)?)?)?)?\s*)?(?:re|e)?minder"
    r"(?=[ ,:]+(?:called|named|titled)\b)[ ,:]+", re.I)


def reminder_fragment(text: str) -> bool:
    return bool(_NAMED_FRAGMENT.match(text))


_LABEL = re.compile(r"^(?:called|named|titled|about|for|to)\b[ ,:]*", re.I)
_SCHEDULE = re.compile(
    r"(?<!\w)(?:(?:for|on)\s+)?(?P<day>today|tomorrow|\d{4}-\d{2}-\d{2})"
    r"[ ,]+(?:at\s+)?(?P<hour>\d{1,2}|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)"
    r"(?::(?P<minute>\d{2}))?\s*(?P<period>[ap]\.?\s*m\.?)?$", re.I)
_HOURS = "one two three four five six seven eight nine ten eleven twelve".split()


def local_now():
    return datetime.now(LOCAL_TIME)


def parse_reminder(text: str, now: datetime) -> Reminder | None:
    """Return None for other action grammars handled by the structured provider."""
    cleaned = " ".join(text.split()).strip(" .!?")
    fragment = _NAMED_FRAGMENT.match(cleaned)
    prefix = fragment or _PREFIX.match(cleaned)
    if not prefix:
        return None
    body = cleaned[prefix.end():]
    label = _LABEL.match(body)
    if label:
        body = body[label.end():]
    when = re.search(r"(?<!\w)(?:today|tomorrow|\d{4}-\d{2}-\d{2})\b", body, re.I)
    if not when:
        # Preserve provider support for other schedules such as weekdays.
        if fragment or (label and (not body or not re.search(
                r"\b(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday|next|in \d+)\b",
                body, re.I))):
            raise AmbiguousReminder()
        return None
    if re.search(r"\b(?:today|tomorrow|\d{4}-\d{2}-\d{2})\b", body[when.end():], re.I):
        raise AmbiguousReminder()
    match = _SCHEDULE.search(body)
    if not match:
        raise AmbiguousReminder()
    title = body[:match.start()].strip(" ,:;\"'\u201c\u201d")
    if not title or len(title) > 160 or re.search(r"\b(?:or|and then|instead of)\b", title, re.I):
        raise AmbiguousReminder()
    day = match["day"].lower()
    current = now.astimezone(LOCAL_TIME)
    try:
        if day in ("today", "tomorrow"):
            target = current.date() + timedelta(days=int(day == "tomorrow"))
        else:
            target = date.fromisoformat(day)
        hour_text = match["hour"].lower()
        hour = int(hour_text) if hour_text.isdigit() else _HOURS.index(hour_text) + 1
        period = match["period"]
        if period:
            if not 1 <= hour <= 12:
                raise ValueError()
            hour = hour % 12 + (12 if period.lower().startswith("p") else 0)
        elif 1 <= hour <= 12:
            raise ValueError()
        due = datetime.combine(target, time(hour, int(match["minute"] or 0)), LOCAL_TIME)
    except ValueError:
        raise AmbiguousReminder() from None
    if due <= current:
        raise AmbiguousReminder()
    return Reminder(title, due)
