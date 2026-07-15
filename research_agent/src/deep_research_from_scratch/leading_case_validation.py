"""Leading-case presence checks and mandatory gap-fill helpers."""

from __future__ import annotations

import logging
import re
from typing import Any

from deep_research_from_scratch.leading_case_seeds import (
    LEADING_CASE_TOPIC_SEEDS,
    leading_case_search_terms,
    prepend_leading_case_queries,
)
from deep_research_from_scratch.source_registry import RetrievedSource

logger = logging.getLogger(__name__)

_NOT_RETRIEVED_RE = re.compile(
    r"leading\s+case\s+not\s+retrieved|not\s+retrieved\s+in\s+(?:this\s+)?(?:turn|search)|"
    r"could\s+not\s+(?:retrieve|locate)\s+(?:the\s+)?leading\s+case",
    re.IGNORECASE,
)


def required_leading_case_names(query: str) -> list[str]:
    """Short names that should appear in corpus/answer for the matched topic."""
    text = query or ""
    names: list[str] = []
    for pattern, terms in LEADING_CASE_TOPIC_SEEDS:
        if pattern.search(text):
            # Prefer first short distinctive token set from each seed group
            for term in terms[:2]:
                names.append(term)
            break
    return names


def _blob_from_sources(sources: list[Any]) -> str:
    parts: list[str] = []
    for src in sources or []:
        if isinstance(src, dict):
            parts.append(str(src.get("title") or ""))
            parts.append(str(src.get("excerpt") or ""))
            parts.append(str(src.get("url") or ""))
        else:
            parts.append(str(getattr(src, "title", "") or ""))
            parts.append(str(getattr(src, "excerpt", "") or ""))
            parts.append(str(getattr(src, "url", "") or ""))
    return " ".join(parts).lower()


def corpus_has_leading_case(query: str, sources: list[Any]) -> bool:
    names = required_leading_case_names(query)
    if not names:
        return True
    blob = _blob_from_sources(sources)
    for name in names:
        # Match distinctive substrings (Praful, Kailash Nath, Ramakrishnan, Lalit Kumar)
        key = name.lower()
        short = key.split(" v ")[0].split(" v. ")[0].strip()
        tokens = [t for t in re.findall(r"[a-z]{4,}", short) if t not in {"state", "union", "india"}]
        if tokens and all(t in blob for t in tokens[:2]):
            return True
        if short in blob:
            return True
    return False


def answer_mentions_leading_case(query: str, response: str) -> bool:
    names = required_leading_case_names(query)
    if not names:
        return True
    lower = (response or "").lower()
    for name in names:
        short = name.lower().split(" v ")[0].split(" v. ")[0].strip()
        tokens = [t for t in re.findall(r"[a-z]{4,}", short) if t not in {"state", "union", "india"}]
        if tokens and all(t in lower for t in tokens[:2]):
            return True
        if short in lower:
            return True
    return False


def leading_case_present_ok(query: str, response: str, sources: list[Any]) -> bool:
    """Pass when topic has no seed, corpus lacks case but answer discloses, or both present."""
    names = required_leading_case_names(query)
    if not names:
        return True
    if _NOT_RETRIEVED_RE.search(response or ""):
        return True
    in_corpus = corpus_has_leading_case(query, sources)
    in_answer = answer_mentions_leading_case(query, response)
    if in_corpus and in_answer:
        return True
    if in_corpus and not in_answer:
        logger.critical("LEADING_CASE_OMITTED: corpus has case but answer omits it")
        return False
    if not in_corpus:
        # Allowed only with explicit disclosure — otherwise fail so gap-fill can run
        logger.critical("LEADING_CASE_MISSING: topic requires %s but corpus lacks it", names[:1])
        return False
    return True


def needs_leading_case_gapfill(query: str, sources: list[Any]) -> bool:
    names = required_leading_case_names(query)
    if not names:
        return False
    return not corpus_has_leading_case(query, sources)


def gapfill_search_queries(query: str) -> list[str]:
    return prepend_leading_case_queries(query, leading_case_search_terms(query))


def append_leading_case_retrieval_note(response: str, query: str) -> str:
    names = required_leading_case_names(query)
    if not names:
        return response
    note = (
        f"\n\n*Note: Leading case not retrieved in this turn "
        f"({names[0]}). Principle stated without fabricating a citation; "
        "verify on indiankanoon.org.*"
    )
    if _NOT_RETRIEVED_RE.search(response or ""):
        return response
    return (response or "").rstrip() + note
