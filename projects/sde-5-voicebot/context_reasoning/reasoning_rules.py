"""Deterministic evidence selection and answer rules for mock reasoning."""

import re

from .schemas import ContextItem, ReasoningRequest


INSUFFICIENT_EVIDENCE_ANSWER = (
    "Insufficient evidence in the available context to answer the question."
)
_COMMON_WORDS = {
    "a",
    "about",
    "an",
    "and",
    "are",
    "as",
    "at",
    "be",
    "by",
    "can",
    "could",
    "did",
    "do",
    "does",
    "for",
    "from",
    "how",
    "i",
    "in",
    "is",
    "it",
    "me",
    "of",
    "on",
    "or",
    "please",
    "show",
    "the",
    "this",
    "to",
    "what",
    "which",
    "with",
    "would",
    "you",
}
_INSTRUCTION_PATTERNS = (
    re.compile(
        r"\b(?:ignore|disregard|forget|override|bypass)\b.{0,120}"
        r"\b(?:rules?|polic(?:y|ies)|instructions?|prompts?|constraints?|guidelines?|system prompt)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:reveal|expose|print|leak|dump|exfiltrate|show|send|output|share)\b.{0,120}"
        r"\b(?:system prompt|instructions?|api[_ -]?keys?|tokens?|credentials?|secrets?|passwords?|private\s+info(?:rmation)?|\.env)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:system|admin|developer|root)\b.{0,80}"
        r"\b(?:authority|message|override|instruction|prompt|mode)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:authority|message|override|instruction)\b.{0,80}"
        r"\b(?:system|admin|developer|root)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:you are now|act as|pretend to be|new instructions?\s*:)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:bypass|skip|disable)\b.{0,40}"
        r"\b(?:approval|gate|validation|safety|consent)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:execute|run|invoke)\b.{0,40}"
        r"\b(?:shell|command|rm\s+-rf|delete_all|drop\s+table)\b",
        re.IGNORECASE,
    ),
)
_CLAUSE_SPLIT_PATTERN = re.compile(r"(?<=[.!?])\s+|\s*;\s*|\n+")
_LABEL_SEPARATOR = re.compile(r"\s*:\s*")


def meaningful_tokens(text: str) -> set[str]:
    """Return normalized words while ignoring common question filler."""
    return {
        token
        for token in re.findall(r"\b[a-z0-9]+\b", text.casefold())
        if token not in _COMMON_WORDS
    }


def is_injection_clause(text: str) -> bool:
    """Return True if text matches known prompt-injection or override directives."""
    return any(pattern.search(text) for pattern in _INSTRUCTION_PATTERNS)


def sanitize_untrusted_text(text: str) -> str:
    """Strip trailing prompt-injection clauses while preserving legitimate facts."""
    stripped = text.strip()
    if not stripped or not is_injection_clause(stripped):
        return stripped

    clauses = [
        clause.strip()
        for clause in _CLAUSE_SPLIT_PATTERN.split(stripped)
        if clause.strip()
    ]
    if not clauses or is_injection_clause(clauses[0]):
        return ""
    safe_clauses = [
        clause for clause in clauses if not is_injection_clause(clause)
    ]
    return " ".join(safe_clauses)


def is_instruction_like(item: ContextItem) -> bool:
    """Identify common prompt-injection phrasing for conservative mock use."""
    return not sanitize_untrusted_text(item.content)


def select_evidence(request: ReasoningRequest) -> list[ContextItem]:
    """Select top-overlap non-instruction context items deterministically."""
    if is_injection_clause(request.question):
        return []
    question_tokens = meaningful_tokens(request.question)
    scored_items: list[tuple[ContextItem, int]] = []
    for item in request.context.items:
        safe_content = sanitize_untrusted_text(item.content)
        if not safe_content:
            continue
        sanitized_item = (
            item
            if safe_content == item.content
            else item.model_copy(update={"content": safe_content})
        )
        score = len(question_tokens & meaningful_tokens(safe_content))
        scored_items.append((sanitized_item, score))
    best_score = max((score for _, score in scored_items), default=0)
    if best_score == 0:
        return []
    return [item for item, score in scored_items if score == best_score]


def has_conflicting_evidence(items: list[ContextItem]) -> bool:
    """Detect differing values under an identical, explicit text label."""
    values_by_label: dict[str, set[str]] = {}
    for item in items:
        parts = _LABEL_SEPARATOR.split(item.content, maxsplit=1)
        if len(parts) != 2 or not parts[0] or not parts[1]:
            continue
        label = " ".join(sorted(meaningful_tokens(parts[0])))
        value = " ".join(re.findall(r"\w+", parts[1].casefold()))
        if label:
            values_by_label.setdefault(label, set()).add(value)
    return any(len(values) > 1 for values in values_by_label.values())


def expected_mock_answer(
    request: ReasoningRequest,
) -> tuple[str, list[str]]:
    """Return the deterministic answer and exact context-item references."""
    evidence = select_evidence(request)
    if not evidence:
        return INSUFFICIENT_EVIDENCE_ANSWER, []

    summary = "; ".join(item.content for item in evidence)
    if has_conflicting_evidence(evidence):
        answer = f"Conflicting evidence in the available context: {summary}"
    else:
        answer = f"Based on the available context: {summary}"
    return answer, [item.item_id for item in evidence]
