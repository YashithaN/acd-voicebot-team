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

    question_tokens = _meaningful_tokens(request.question)
    scored_items = [
        (item, len(question_tokens & _meaningful_tokens(item.content)))
        for item in request.context.items
    ]
    best_score = max((score for _, score in scored_items), default=0)

    if best_score == 0:
        answer = (
            "Insufficient evidence in the available context to answer the question."
        )
        grounded_item_ids = []
        confidence = 0.0
    else:
        relevant_items = [
            item for item, score in scored_items if score == best_score
        ]
        summary = "; ".join(item.content for item in relevant_items)
        answer = f"Based on the available context: {summary}"
        grounded_item_ids = [item.item_id for item in relevant_items]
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