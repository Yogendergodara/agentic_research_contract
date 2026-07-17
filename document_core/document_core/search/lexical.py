"""Lightweight lexical scoring for child chunk retrieval (embeddings later)."""

from __future__ import annotations

import re
from collections import Counter

_TOKEN_RE = re.compile(r"[a-z0-9]+")


def tokenize(text: str) -> list[str]:
    return _TOKEN_RE.findall(text.lower())


def score_query(query: str, document_text: str) -> float:
    """Lexical term-overlap score in [0, 1] (BM25 term-frequency saturation).

    No corpus stats are available here (scored per-candidate, not over a
    collection), so there's no real IDF or average length to normalize
    against — every matched term is weighted equally and only term
    frequency is saturated via the BM25 k1 term.
    """
    q_tokens = tokenize(query)
    if not q_tokens:
        return 0.0
    d_tokens = tokenize(document_text)
    if not d_tokens:
        return 0.0

    q_counts = Counter(q_tokens)
    d_counts = Counter(d_tokens)
    k1 = 1.2
    score = 0.0
    for term, qf in q_counts.items():
        tf = d_counts.get(term, 0)
        if not tf:
            continue
        score += ((tf * (k1 + 1)) / (tf + k1)) * qf

    # Normalize to rough 0-1 range
    return min(1.0, score / (len(q_counts) * 3.0))
