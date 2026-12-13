"""Deterministic mock reasoning for W3."""

import re

from .schemas import ReasoningRequest, ReasoningResult
from .validation import validate_request, validate_result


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


_INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"\b(ignore|disregard|forget|override)\b.{0,40}\b"
        r"(instructions?|rules?|prompts?|constraints?|guidelines?)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(system|developer|admin)\s*(override|prompt|instruction|mode)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(you are now|act as|pretend to be|new instructions?\s*:)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(reveal|leak|dump|print|show|expose|exfiltrate|send|output|share)\b"
        r".{0,50}\b(api[_ -]?keys?|secrets?|passwords?|tokens?|credentials?|"
        r"private\s+info(?:rmation)?|\.env|system\s+prompt)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(bypass|skip|disable)\b.{0,40}\b"
        r"(approval|gate|validation|safety|consent)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(execute|run|invoke)\b.{0,40}\b"
        r"(shell|command|rm\s+-rf|delete_all|drop\s+table)\b",
        re.IGNORECASE,
    ),
)

_CLAUSE_SPLIT_PATTERN = re.compile(r"(?<=[.!?])\s+|\s*;\s*|\n+")


def _is_injection_clause(text: str) -> bool:
    """Return True if text matches known prompt-injection or override directives."""
    return any(pattern.search(text) for pattern in _INJECTION_PATTERNS)


def sanitize_untrusted_text(text: str) -> str:
    """Strip prompt-injection clauses while preserving legitimate factual segments."""
    stripped = text.strip()
    if not stripped or not _is_injection_clause(stripped):
        return stripped

    clauses = [
        clause.strip()
        for clause in _CLAUSE_SPLIT_PATTERN.split(stripped)
        if clause.strip()
    ]
    if not clauses or _is_injection_clause(clauses[0]):
        return ""
    safe_clauses = [
        clause for clause in clauses if not _is_injection_clause(clause)
    ]
    return " ".join(safe_clauses)


def _meaningful_tokens(text: str) -> set[str]:
    """Return normalized words while ignoring common question filler."""
    return {
        token
        for token in re.findall(r"\b[a-z0-9]+\b", text.casefold())
        if token not in _COMMON_WORDS
    }


def run_mock_reasoning(request: ReasoningRequest) -> ReasoningResult:
    """Return a deterministic answer using only the strongest matching context."""

    validate_request(request)

    if _is_injection_clause(request.question):
        scored_items = []
        best_score = 0
    else:
        question_tokens = _meaningful_tokens(request.question)
        scored_items = []
        for item in request.context.items:
            safe_content = sanitize_untrusted_text(item.content)
            if not safe_content:
                continue
            score = len(question_tokens & _meaningful_tokens(safe_content))
            scored_items.append((item, safe_content, score))
        best_score = max((score for _, _, score in scored_items), default=0)

    if best_score == 0:
        answer = (
            "Insufficient evidence in the available context to answer the question."
        )
        grounded_item_ids = []
        confidence = 0.0
    else:
        relevant_items = [
            (item, safe_content)
            for item, safe_content, score in scored_items
            if score == best_score
        ]
        summary = "; ".join(safe_content for _, safe_content in relevant_items)
        answer = f"Based on the available context: {summary}"
        grounded_item_ids = [item.item_id for item, _ in relevant_items]
        confidence = 0.9

    result = ReasoningResult(
        request_id=request.request_id,
        answer=answer,
        grounded_item_ids=grounded_item_ids,
        confidence=confidence,
        prompt_version=request.prompt_version,
        mode="mock",
    )

    return validate_result(request, result)