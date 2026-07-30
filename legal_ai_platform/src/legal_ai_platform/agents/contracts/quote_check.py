"""Grounding helpers for ContractAgent quotes and truncation."""

from __future__ import annotations

import re
from typing import Any


QUESTION_TYPES: frozenset[str] = frozenset(
    {"locate", "explain", "yes_no", "summarize"}
)
NEEDS_QUOTE: frozenset[str] = frozenset({"locate", "explain", "yes_no"})

QUOTE_VERIFY_FAILED_SUMMARY = (
    "I couldn’t verify a quote in the contract text for that."
)
QUOTE_MISSING_SUMMARY = (
    "I couldn’t find a verifiable quote in the contract text to support that answer."
)
NO_CONTRACT_SUMMARY = (
    "No contract text is available on this thread. Paste contract text to ask about it."
)
NO_CONTRACT_ID_ONLY_SUMMARY = (
    "This Q&A mode needs pasted contract text. "
    "A contract document ID alone isn't loaded yet — paste the text to ask questions about it, "
    "or run a full policy review instead."
)
TRUNCATION_NOTE = (
    " Note: the contract text was truncated for analysis; answers cover only the kept portion."
)


def normalize_for_quote(text: str) -> str:
    """Casefold, normalize smart quotes, dashes, non-breaking spaces, collapse whitespace."""
    s = text.casefold()
    s = (
        s.replace("\u2018", "'")
        .replace("\u2019", "'")
        .replace("\u201c", '"')
        .replace("\u201d", '"')
        .replace("\u2013", "-")
        .replace("\u2014", "-")
        .replace("\u00a0", " ")
    )
    s = re.sub(r"\s+", " ", s).strip()
    return s


def quote_ok(quote: str, contract_text: str) -> bool:
    """True iff normalized quote is a substring of normalized contract_text."""
    q = normalize_for_quote(quote or "")
    c = normalize_for_quote(contract_text or "")
    if not q or not c:
        return False
    return q in c


def truncate_contract_text(
    text: str, max_chars: int
) -> tuple[str, dict[str, Any]]:
    """Keep the start of the contract; report truncation metadata."""
    original = len(text)
    if max_chars <= 0 or original <= max_chars:
        return text, {
            "applied": False,
            "kept_chars": original,
            "original_chars": original,
        }
    kept = text[:max_chars]
    return kept, {
        "applied": True,
        "kept_chars": len(kept),
        "original_chars": original,
    }


def coerce_question_type(value: Any) -> str:
    """Hard allowlist; unknown → explain (still quote-gated)."""
    cleaned = str(value or "").strip().lower()
    if cleaned in QUESTION_TYPES:
        return cleaned
    return "explain"


def needs_quote(question_type: str) -> bool:
    return question_type in NEEDS_QUOTE
