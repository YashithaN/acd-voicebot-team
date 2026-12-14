"""Retrieve reviewed facts locally. Never accept a citation supplied by a model."""
from functools import lru_cache
from pathlib import Path
import re
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, field_validator, model_validator

from .reminder_intent import reminder_fragment

PUBLISHERS = {"www.icc-cricket.com": "ICC", "www.bcci.tv": "BCCI"}
CATALOG = Path(__file__).with_name("official_results.json")
UNVERIFIED = "I can't verify that from reliable sources."


class Source(BaseModel):
    title: str
    url: str


class Evidence(BaseModel):
    answer: str = UNVERIFIED
    sources: tuple[Source, ...] = ()


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_min_length=1)
    source: str

    @field_validator("source")
    @classmethod
    def official_source(cls, url):
        parsed = urlsplit(url)
        if parsed.scheme != "https" or parsed.netloc not in PUBLISHERS or not parsed.path.strip("/"):
            raise ValueError("Expected an official article or scorecard")
        return url


class Fact(Record):
    """A single reviewed subject/attribute/value, independent of sport or edition."""
    subject: str
    aliases: list[str] = Field(default_factory=list)
    attribute: str
    value: str


def terms(text: str) -> frozenset[str]:
    # Require the subject AND the requested attribute, with no extra qualifiers.
    words = normalize(text).split()
    return frozenset(words) - {"who", "what", "which", "was", "is", "of", "the", "in",
                               "at", "for", "a", "please", "tell", "me", "won"}


@lru_cache(maxsize=1)
def load_facts(path: Path = CATALOG.with_name("official_facts.json")):
    index = {}
    for fact in TypeAdapter(list[Fact]).validate_json(path.read_bytes()):
        for subject in [fact.subject, *fact.aliases]:
            key = terms(subject) | terms(fact.attribute)
            if not terms(subject) or not terms(fact.attribute) or index.get(key, fact) != fact:
                raise ValueError("Ambiguous fact")
            index[key] = fact
    return index


def reference(url, label):
    return Source(title=f"{PUBLISHERS[urlsplit(url).netloc]}: {label}", url=url)


class Match(Record):
    winner: str
    loser: str
    margin: str = Field(pattern=r"^(?:[1-9]\d*|[a-z]+) (?:runs?|wickets?)$")

    @model_validator(mode="after")
    def distinct_teams(self):
        if self.winner == self.loser:
            raise ValueError("Conflicting result")
        return self


class Group(Record):
    team: str
    position: str
    wins: int = Field(ge=0)
    played: int = Field(gt=0)


class Edition(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    competition: str = Field(min_length=1)
    format: Literal["odi", "t20"]
    year: int
    final: Match
    semifinal: Match | None = None
    group: Group | None = None

    @model_validator(mode="after")
    def consistent(self):
        if self.group and self.group.wins > self.group.played:
            raise ValueError("Inconsistent group record")
        if self.semifinal and self.semifinal.winner not in (self.final.winner, self.final.loser):
            raise ValueError("Semifinal winner missing from final")
        return self


@lru_cache(maxsize=1)
def load_editions(path: Path = CATALOG) -> dict[tuple[str, int], Edition]:
    rows = TypeAdapter(list[Edition]).validate_json(path.read_bytes())
    index = {(row.format, row.year): row for row in rows}
    if len(index) != len(rows):
        raise ValueError("Conflicting editions")
    return index


def render(edition: Edition, query: str) -> Evidence:
    """Only render supported fields. Each included stage supplies its own citation."""
    final, semi, group = edition.final, edition.semifinal, edition.group
    group_query = re.search(r"\b(group|league|table|standings?|rank(?:ing)?|position)\b", query)
    semi_query = re.search(r"\bsemi(?:\s?finals?)?\b", query)
    if (group_query and not group) or (semi_query and not semi):
        return Evidence()
    if re.search(r"\bhow many\b", query) and not group_query and not re.search(
            r"\bby how many (?:wickets|runs)\b", query):
        return Evidence()
    if re.search(r"\b(?:what|which|who)\b.*\bplayer\b(?!\s+world\s?cup)", query):
        return Evidence()

    participants = {final.winner, final.loser}
    if semi:
        participants.update([semi.winner, semi.loser])
    if group:
        participants.add(group.team)
    # Reject unsupported teams, other sports, competitions and missing statistics.
    remaining = query
    for name in sorted(participants, key=len, reverse=True):
        remaining = re.sub(r"\b" + re.escape(name.casefold()) + r"\b", "", remaining)
    if set(remaining.split()) - RESULT_WORDS - {str(edition.year)}:
        return Evidence()
    if group_query and group and any(name.casefold() in query for name in participants - {group.team}):
        return Evidence()
    if semi_query and semi and any(name.casefold() in query for name in participants - {semi.winner, semi.loser}):
        return Evidence()

    title = f"{edition.year} {edition.competition}"
    parts = [f"{final.loser} finished as runners-up in the {title}."]
    citations = {}
    if group:
        wins = f"all {group.wins}" if group.wins == group.played else f"{group.wins} of {group.played}"
        parts.append(f"{group.team} finished {group.position} in the group stage, winning {wins} matches.")
        citations[group.source] = "Group stage"
    if semi:
        parts.append(f"{semi.winner} defeated {semi.loser} by {semi.margin} in the semifinal.")
        citations[semi.source] = "Group stage and semifinal" if semi.source in citations else "Semifinal"
    parts.append(f"{final.winner} defeated {final.loser} by {final.margin} in the final.")
    citations[final.source] = "Final result" if final.source not in citations else "Tournament results"
    sources = tuple(reference(url, label) for url, label in citations.items())
    return Evidence(answer=" ".join(parts), sources=sources)


# Restrict matches to questions about outcomes. A year and competition alone
# cannot justify, for example, answering a question about an individual score.
RESULT_WORDS = set("""
a about actually after all an and as at be beat beaten before by came
can champions cup cricket cwc defeat defeated did do does eliminated end ended exit
exited final finals finish finished first for from get give go group had happen journey
happened has have how i icc in into is it league lose lost made make many match
matches me men mens of on or odi out perform performance place played player please
position qualify qualified rank ranked ranking reach reached record result results runner runners
runs s second third fourth fifth sixth seventh eighth ninth tenth semi semifinal semifinals stage standing standings summary
table t20 team tell that the their them they though through to top topped tournament
up vs was were what where which who wickets win winner winners wins with won world really this
worldcup would you
""".split())
SPORT = re.compile(r"\b(world\s?cup|cwc|cricket|icc|bcci|t20|odi|ipl|tournament|"
                   r"standings?|semi\s?finals?|finals?|wickets?|group stage|runners? up)\b")
FACT = re.compile(r"\b(who|when|where|which|how many|how much|how long|how old|"
                  r"what (?:is|was|are|were|did|happened)|did|latest|current|news|"
                  r"statistics?|stats?|score|record|won|defeated|capital of|population|"
                  r"verify|fact check|[12]\d{3})\b")
ACTION = re.compile(r"\b(remind me|reminders?|tasks?|to do list|todos?)\b")


def normalize(text):
    text = re.sub(r"\bt[\s-]?20\b", "t20", text.casefold())
    text = re.sub(r"\b([1-9]|10)(?:st|nd|rd|th)\b", "position", text)
    return " ".join(re.findall(r"\w+", text))


def action_request(q):
    if reminder_fragment(q):
        return True
    if not ACTION.search(q):
        return False
    return bool(re.match(
        r"^(?:(?:please|can you|could you|would you|i want to|i need to|i need|let s) )*"
        r"(?:remind me|create|add|schedule|set|make|delete|remove|change|edit|update|"
        r"reschedule|move|cancel|show|give me|list|read|what are my|what is my|my|"
        r"do i have|any|tasks?|reminders?)\b", q))


def unsupported_claim(text: str) -> bool:
    """Second gate for claims the model emits on an unclassified turn."""
    q = normalize(text)
    return bool(SPORT.search(q) or re.search(
        r"\b(?:champions?|won|defeated|eliminated|finished|ranked|scored|"
        r"lost (?:to|by)|(?:\d+|one|two|three|four|five|six|seven|eight|nine) "
        r"(?:wins?|runs?|goals?|points?|matches)|[12]\d{3})\b", q)
        or re.search(r"https?://|\d\s*%", text, re.I))


def requires_evidence(text):
    return bool(SPORT.search(text) or FACT.search(text))


class FactResolver:
    """Per-session topic carryover. History disambiguates queries but is never evidence."""
    def __init__(self, loader=load_editions):
        self.loader = loader
        self.topic = None

    def lookup(self, question: str) -> Evidence | None:
        q = normalize(question)
        years = set(re.findall(r"\b[12]\d{3}\b", q))
        previous = self.topic
        self.topic = None
        if action_request(q):
            return None
        try:
            fact = load_facts().get(terms(q))
        except (ValueError, OSError):
            return Evidence() if requires_evidence(q) else None
        if fact:
            return Evidence(answer=f"{fact.subject}. {fact.attribute}: {fact.value}.",
                            sources=(reference(fact.source, fact.attribute),))
        cup = re.search(r"\b(world\s?cup|cwc)\b", q)
        follow = previous and (SPORT.search(q) or years or re.search(
            r"\b(what about|how about|they|them|who won|who beat|who did|who lost|how many)\b", q))
        if not (cup or follow):
            if SPORT.search(q) or (FACT.search(q) and not re.search(
                    r"\b(what (can|did) you|how (are|do) you|what is my|who are you)\b", q)):
                return Evidence()
            return None
        if len(years) > 1 or re.search(r"\b(fifa|football|soccer|rugby|women|womens|u19|under 19)\b", q):
            return Evidence()
        if "t20" in q and "odi" in q:
            return Evidence()
        fmt = "t20" if "t20" in q else "odi" if cup or "odi" in q else previous[0]
        year = int(next(iter(years))) if years else previous[1] if previous else None
        self.topic = (fmt, year)
        if not year:
            return Evidence(answer=UNVERIFIED + " Which tournament year do you mean?")
        try:
            edition = self.loader().get(self.topic)
            return render(edition, q) if edition else Evidence()
        except (ValueError, OSError):
            return Evidence()
