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


_RUPEE_OR_PCT_RE = re.compile(
    r"(?:₹|rs\.?\s*|inr\s*)\s*[\d,]+(?:\.\d+)?(?:\s*(?:lakh|lac|crore|cr))?"
    r"|[\d,]+\s*%",
    re.IGNORECASE,
)


def _strip_unsupported_figures(answer: str) -> str:
    """Remove ₹/% figures when schedule corpus is missing — leave honest gap text."""
    stripped = _RUPEE_OR_PCT_RE.sub("[figure omitted — schedule not retrieved]", answer or "")
    return stripped


_UNVERIFIED_FIGURE_TAG = " (unverified — confirm against official schedule)"


def _fragment_supported_by_corpus(
    fragment: str, corpus_lower: str, corpus_digits: str
) -> bool:
    """True when a raw ₹/% fragment from the answer text appears in the corpus.

    Digit-based so it is robust to formatting ("₹5 crore" vs "5,00,00,000").
    """
    frag = (fragment or "").lower().strip()
    if not frag:
        return True
    digits = re.sub(r"[^\d]", "", frag.replace("%", ""))
    if digits and digits in corpus_digits:
        return True
    if "%" in frag and frag in corpus_lower:
        return True
    return False


def _has_supported_figure(answer: str, corpus: str) -> bool:
    """True when at least one ₹/% figure in the answer is grounded in the corpus."""
    corpus_lower = (corpus or "").lower()
    corpus_digits = re.sub(r"[^\d]", "", corpus_lower)
    for frag in _RUPEE_OR_PCT_RE.findall(answer or ""):
        if _fragment_supported_by_corpus(frag, corpus_lower, corpus_digits):
            return True
    return False


def _flag_unsupported_figures(answer: str, corpus: str) -> str:
    """Tag only the ₹/% figures NOT found in corpus; leave verified figures intact."""
    corpus_lower = (corpus or "").lower()
    corpus_digits = re.sub(r"[^\d]", "", corpus_lower)

    def _repl(match: "re.Match[str]") -> str:
        frag = match.group(0)
        if _fragment_supported_by_corpus(frag, corpus_lower, corpus_digits):
            return frag
        if _UNVERIFIED_FIGURE_TAG.strip() in (frag or ""):
            return frag  # already tagged
        return frag + _UNVERIFIED_FIGURE_TAG

    return _RUPEE_OR_PCT_RE.sub(_repl, answer or "")


def enforce_numeric_authority(answer: str, corpus: str, *, query: str = "") -> tuple[str, bool]:
    """Fail-closed: strip unsupported figures or require UNVERIFIED label.

    When schedule text is absent from corpus, never emit oscillating invented
    numbers — strip figures and mark UNVERIFIED.

    Returns (possibly modified answer, passed).
    """
    if not is_rate_or_fee_query(query):
        return answer, True
    if not (answer or "").strip():
        return answer, True
    if figures_supported_by_corpus(answer, corpus):
        return answer, True
    if answer_marks_unverified(answer) and not extract_numeric_figures(answer):
        return answer, True

    # Some figures are unsupported. Safe middle ground (chosen policy): if AT LEAST
    # ONE figure is grounded in a retrieved source (e.g. the verified rate/schedule),
    # keep the answer and tag ONLY the unverified figures (e.g. a computed total)
    # so the useful, verified content survives instead of refusing the whole thing.
    # If NOTHING is grounded, fall back to the strict strip + UNVERIFIED refusal so
    # a fully-unverified number is never presented as fact.
    if _has_supported_figure(answer, corpus):
        logger.info(
            "numeric_authority: retaining verified figures, tagging unverified ones"
        )
        flagged = _flag_unsupported_figures(answer, corpus)
        note = (
            "\n\n*Figures tagged “unverified” above could not be matched to a "
            "retrieved official schedule/notification this turn (e.g. a computed "
            "total, or a rate not found in the fetched sources). Confirm the exact "
            "amount against the official source (eGazette / court-fee rules / RBI or "
            "RERA notification) before relying on it.*"
        )
        if "could not be matched to a" not in flagged:
            flagged = flagged.rstrip() + note
        return flagged, False

    logger.warning("numeric_authority: unsupported figures for rate query — stripping + labeling")
    cleaned = _strip_unsupported_figures(answer)
    # If figures remain somehow, still mark unverified
    note = (
        f"\n\n*{_UNVERIFIED_LABEL}. No matching fee schedule or notification excerpt "
        "was retrieved this turn. Verify the exact amount against the official "
        "Court-Fees / stamp schedule (e.g. Delhi High Court fees rules / eGazette) "
        "before relying on any figure.*"
    )
    if _UNVERIFIED_LABEL.lower() not in cleaned.lower():
        cleaned = cleaned.rstrip() + note
    return cleaned, False


def _norm_key(query: str) -> str:
    return re.sub(r"\s+", " ", (query or "").strip().lower())


def get_cached_answer(
    conversation_id: str,
    query: str,
    *,
    corpus: str = "",
) -> str | None:
    """Return a previously validated answer for a near-repeat question in this session.

    When ``corpus`` is provided, re-validate figures against the current turn's
    sources. If the cached answer has unsupported figures and is not already
    marked UNVERIFIED, invalidate and return None — never flip to a new invented
    number.
    """
    if not conversation_id or not query:
        return None
    key = _norm_key(query)
    with _cache_lock:
        entries = _ANSWER_CACHE.get(conversation_id) or []
    for prior_q, answer in reversed(entries):
        if prior_q == key or queries_are_near_repeat(query, prior_q):
            if corpus and is_rate_or_fee_query(query):
                if figures_supported_by_corpus(answer, corpus) or answer_marks_unverified(answer):
                    return answer
                logger.info(
                    "numeric_authority: cache invalidated — figures not in current corpus"
                )
                return None
            return answer
    return None


def store_cached_answer(conversation_id: str, query: str, answer: str) -> None:
    """Store rate/fee answers; prefer UNVERIFIED locks so figures cannot oscillate."""
    if not conversation_id or not query or not (answer or "").strip():
        return
    key = _norm_key(query)
    with _cache_lock:
        bucket = _ANSWER_CACHE.setdefault(conversation_id, [])
        # If we already have an UNVERIFIED answer for this query, do not overwrite
        # with a newly invented numeric figure.
        for i, (prior_q, prior_a) in enumerate(bucket):
            if prior_q == key or queries_are_near_repeat(query, prior_q):
                if answer_marks_unverified(prior_a) and not answer_marks_unverified(answer):
                    if extract_numeric_figures(answer) and not figures_supported_by_corpus(
                        answer, prior_a
                    ):
                        logger.info(
                            "numeric_authority: refusing to overwrite UNVERIFIED cache "
                            "with unsupported figures"
                        )
                        return
                bucket[i] = (key, answer)
                return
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
