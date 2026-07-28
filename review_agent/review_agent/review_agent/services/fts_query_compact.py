"""Compact keyword FTS queries (kill-switched; default OFF keeps full query)."""

from __future__ import annotations

import re

_TOKEN_RE = re.compile(r"[A-Za-z0-9]{3,}")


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
    """Short keyword query for FTS (avoids long meaning-first AND collapse)."""
    return " ".join(extract_fts_terms(query, max_terms=max_terms))
