"""Production-safe FTS query shaping (kill-switched; default preserves legacy AND)."""

from __future__ import annotations

import re
from typing import Literal

FtsQueryMode = Literal["plain", "websearch", "or_terms"]

_TOKEN_RE = re.compile(r"[A-Za-z0-9]{3,}")
_OR_SPLIT_RE = re.compile(r"\s+OR\s+", re.IGNORECASE)


def extract_fts_terms(query: str, *, max_terms: int = 12) -> list[str]:
    """Stable unique tokens for FTS (order-preserving, length >= 3)."""
    terms: list[str] = []
    seen: set[str] = set()
    for token in _TOKEN_RE.findall((query or "").lower()):
        if token in seen:
            continue
        seen.add(token)
        terms.append(token)
        if len(terms) >= max(1, int(max_terms)):
            break
    return terms


def compact_fts_query(query: str, *, max_terms: int = 12) -> str:
    """Short keyword query for FTS (avoids 2k-char meaning-first AND collapse)."""
    return " ".join(extract_fts_terms(query, max_terms=max_terms))


def normalize_fts_query_for_mode(query: str, mode: FtsQueryMode, *, max_terms: int = 12) -> str:
    """
    Shape the bound :query string for the chosen Postgres tsquery builder.

    - plain: unchanged (legacy plainto_tsquery AND behavior)
    - websearch: unchanged text (websearch_to_tsquery)
    - or_terms: 'a OR b OR c' for websearch_to_tsquery (OR recall)
    """
    raw = (query or "").strip()
    if not raw:
        return ""
    normalized = mode if mode in ("plain", "websearch", "or_terms") else "plain"
    if normalized == "or_terms":
        terms = extract_fts_terms(raw, max_terms=max_terms)
        if not terms:
            return raw
        return " OR ".join(terms)
    return raw


def fts_tsquery_sql(mode: FtsQueryMode) -> str:
    """SQL expression that builds a tsquery from bound :query."""
    normalized = mode if mode in ("plain", "websearch", "or_terms") else "plain"
    if normalized == "plain":
        return "plainto_tsquery('english', :query)"
    # websearch + or_terms (or_terms query already contains OR)
    return "websearch_to_tsquery('english', :query)"
