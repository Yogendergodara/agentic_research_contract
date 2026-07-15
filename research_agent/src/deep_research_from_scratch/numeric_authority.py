"""Fail-closed numeric authority for court-fee / rate / schedule answers.

Prevents Mode-1 invention and cross-turn figure drift by requiring figures to
appear in fetched corpus text, and by caching validated answers per session.
"""

from __future__ import annotations

import logging
import re
import threading
from typing import Any

from deep_research_from_scratch.numeric_consistency import (
    extract_numeric_figures,
    queries_are_near_repeat,
)
from deep_research_from_scratch.retrieval_mode import _REGULATORY_RATE_RE

logger = logging.getLogger(__name__)

_UNVERIFIED_LABEL = "UNVERIFIED — schedule not retrieved"

_SCHEDULE_SITE_QUERIES = (
    "site:egazette.gov.in",
    "site:indiacode.nic.in",
    "site:delhihighcourt.nic.in",
    "site:rbi.org.in",
    "site:rera",
)

_cache_lock = threading.Lock()
# conversation_id -> list of (normalized_query_key, answer)
_ANSWER_CACHE: dict[str, list[tuple[str, str]]] = {}


def is_rate_or_fee_query(query: str) -> bool:
    return bool(_REGULATORY_RATE_RE.search(query or ""))


def schedule_first_search_queries(query: str, existing: list[str] | None = None) -> list[str]:
    """Prepend official schedule/notification domains for rate/fee questions."""
    base = list(existing or [])
    if not is_rate_or_fee_query(query):
        return base
    topic = re.sub(r"\s+", " ", (query or "").strip())[:180]
    prepended: list[str] = []
    seen = {q.lower() for q in base}
    for site in _SCHEDULE_SITE_QUERIES:
        q = f"{site} {topic}".strip()
        if q.lower() not in seen:
            seen.add(q.lower())
            prepended.append(q)
    # Generic schedule keywords
    for extra in (
        f"court fee schedule {topic}",
        f"stamp duty notification {topic}",
        f"RERA interest rate notification {topic}",
    ):
        if extra.lower() not in seen and _REGULATORY_RATE_RE.search(extra):
            seen.add(extra.lower())
            prepended.append(extra)
    return prepended + base


def corpus_text_from_sources(sources: list[Any]) -> str:
    parts: list[str] = []
    for src in sources or []:
        if isinstance(src, dict):
            parts.append(str(src.get("title") or ""))
            parts.append(str(src.get("excerpt") or src.get("snippet") or ""))
        else:
            parts.append(str(getattr(src, "title", "") or ""))
            parts.append(str(getattr(src, "excerpt", "") or ""))
    return "\n".join(parts)


def figures_supported_by_corpus(answer: str, corpus: str) -> bool:
    """True when every amount/% in the answer appears literally in corpus text."""
    figs = extract_numeric_figures(answer)
    if not figs:
        return True
    corpus_figs = extract_numeric_figures(corpus)
    corpus_lower = (corpus or "").lower()
    for fig in figs:
        # Direct normalized match against corpus-extracted figures
        if fig in corpus_figs:
            continue
        # Raw digit presence (e.g. "10000" or "10,000" or "5 lakh")
        digits = re.sub(r"[^\d]", "", fig.replace("%", ""))
        if digits and digits in re.sub(r"[^\d]", "", corpus_lower):
            continue
        if fig.endswith("%") and fig in corpus_lower:
            continue
        return False
    return True


def answer_marks_unverified(answer: str) -> bool:
    lower = (answer or "").lower()
    return (
        _UNVERIFIED_LABEL.lower() in lower
        or "schedule not retrieved" in lower
        or "figure unconfirmed" in lower
        or "unverified" in lower and ("fee" in lower or "rate" in lower or "₹" in (answer or ""))
    )


def enforce_numeric_authority(answer: str, corpus: str, *, query: str = "") -> tuple[str, bool]:
    """Fail-closed: strip unsupported figures or require UNVERIFIED label.

    Returns (possibly modified answer, passed).
    """
    if not is_rate_or_fee_query(query):
        return answer, True
    if not (answer or "").strip():
        return answer, True
    if figures_supported_by_corpus(answer, corpus):
        return answer, True
    if answer_marks_unverified(answer):
        return answer, True

    logger.warning("numeric_authority: unsupported figures for rate query — labeling unverified")
    # Soften: append mandatory label rather than inventing a third number
    note = (
        f"\n\n*{_UNVERIFIED_LABEL}. The rupee/percent figures above could not be "
        "matched to a retrieved fee schedule or notification excerpt; verify against "
        "the official schedule before relying on them.*"
    )
    return (answer or "").rstrip() + note, False


def _norm_key(query: str) -> str:
    return re.sub(r"\s+", " ", (query or "").strip().lower())


def get_cached_answer(conversation_id: str, query: str) -> str | None:
    """Return a previously validated answer for a near-repeat question in this session."""
    if not conversation_id or not query:
        return None
    key = _norm_key(query)
    with _cache_lock:
        entries = _ANSWER_CACHE.get(conversation_id) or []
    for prior_q, answer in reversed(entries):
        if prior_q == key or queries_are_near_repeat(query, prior_q):
            return answer
    return None


def store_cached_answer(conversation_id: str, query: str, answer: str) -> None:
    """Store only after numeric authority has passed (or non-rate query)."""
    if not conversation_id or not query or not (answer or "").strip():
        return
    key = _norm_key(query)
    with _cache_lock:
        bucket = _ANSWER_CACHE.setdefault(conversation_id, [])
        bucket.append((key, answer))
        # Cap per conversation
        if len(bucket) > 40:
            del bucket[:-40]


def clear_answer_cache(conversation_id: str | None = None) -> None:
    with _cache_lock:
        if conversation_id:
            _ANSWER_CACHE.pop(conversation_id, None)
        else:
            _ANSWER_CACHE.clear()
