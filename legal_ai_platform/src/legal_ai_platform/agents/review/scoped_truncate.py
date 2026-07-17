"""Case 3 quote-window truncation (does not change Case 1 head truncate)."""

from __future__ import annotations

import re
from typing import Any

from legal_ai_platform.agents.contracts.quote_check import normalize_for_quote

WINDOW_BEFORE_RATIO = 0.25

_STOPWORDS = frozenset(
    {
        "about",
        "after",
        "against",
        "does",
        "from",
        "have",
        "into",
        "match",
        "our",
        "policy",
        "shall",
        "should",
        "that",
        "their",
        "there",
        "these",
        "this",
        "those",
        "under",
        "what",
        "when",
        "where",
        "which",
        "with",
        "would",
        "your",
    }
)


def window_contract_text(
    text: str,
    max_chars: int,
    *,
    contract_quote: str | None = None,
    section_id: str | None = None,
    query: str | None = None,
) -> tuple[str, dict[str, Any]]:
    """Keep up to max_chars, preferring a window around quote / section / query.

    When text fits, returns unchanged with applied=False.
    """
    original = len(text)
    if max_chars <= 0 or original <= max_chars:
        return text, {
            "applied": False,
            "mode": "none",
            "kept_chars": original,
            "original_chars": original,
            "window_start": 0,
            "window_end": original,
        }

    anchor: int | None = None
    mode = "head"

    quote = (contract_quote or "").strip()
    if quote:
        span = find_quote_span(quote, text)
        if span is not None:
            anchor = span[0]
            mode = "quote_window"

    if anchor is None:
        sid = (section_id or "").strip()
        if sid:
            pos = _find_section_anchor(sid, text)
            if pos is not None:
                anchor = pos
                mode = "section_window"

    if anchor is None:
        pos = _find_query_anchor(query or "", text)
        if pos is not None:
            anchor = pos
            mode = "query_window"

    if anchor is None:
        kept = text[:max_chars]
        return kept, {
            "applied": True,
            "mode": "head",
            "kept_chars": len(kept),
            "original_chars": original,
            "window_start": 0,
            "window_end": len(kept),
        }

    before = int(max_chars * WINDOW_BEFORE_RATIO)
    start = max(0, anchor - before)
    end = min(original, start + max_chars)
    start = max(0, end - max_chars)
    kept = text[start:end]
    return kept, {
        "applied": True,
        "mode": mode,
        "kept_chars": len(kept),
        "original_chars": original,
        "window_start": start,
        "window_end": end,
    }


def find_quote_span(quote: str, text: str) -> tuple[int, int] | None:
    """Return (start, end) in original text for quote, or None."""
    q = (quote or "").strip()
    if not q or not text:
        return None

    # Fast path: casefold exact substring (same length as original slice).
    folded_text = text.casefold()
    folded_q = q.casefold()
    idx = folded_text.find(folded_q)
    if idx >= 0:
        return idx, idx + len(q)

    # Normalized path (smart quotes / whitespace) with index map.
    norm_text, index_map = _normalize_with_map(text)
    norm_q = normalize_for_quote(q)
    if not norm_q:
        return None
    pos = norm_text.find(norm_q)
    if pos < 0:
        return None
    start = index_map[pos]
    end = index_map[pos + len(norm_q) - 1] + 1
    return start, end


def _normalize_with_map(text: str) -> tuple[str, list[int]]:
    """Like normalize_for_quote, but map each normalized char → original index."""
    s = (
        text.casefold()
        .replace("\u2018", "'")
        .replace("\u2019", "'")
        .replace("\u201c", '"')
        .replace("\u201d", '"')
    )
    out: list[str] = []
    index_map: list[int] = []
    prev_space = False
    for i, ch in enumerate(s):
        if ch.isspace():
            if out and not prev_space:
                out.append(" ")
                index_map.append(i)
            prev_space = True
            continue
        prev_space = False
        out.append(ch)
        index_map.append(i)
    # Trim leading/trailing space in normalized form
    start = 0
    end = len(out)
    while start < end and out[start] == " ":
        start += 1
    while end > start and out[end - 1] == " ":
        end -= 1
    return "".join(out[start:end]), index_map[start:end]


def _find_section_anchor(section_id: str, text: str) -> int | None:
    sid = section_id.strip()
    if not sid:
        return None
    # Prefer line-start / heading-like matches
    pattern = re.compile(
        rf"(?m)^(?:\s*(?:section|clause|article)\s+)?{re.escape(sid)}\b",
        flags=re.IGNORECASE,
    )
    match = pattern.search(text)
    if match:
        return match.start()
    folded = text.casefold()
    idx = folded.find(sid.casefold())
    return idx if idx >= 0 else None


def _find_query_anchor(query: str, text: str) -> int | None:
    tokens = [
        t
        for t in re.findall(r"[A-Za-z][A-Za-z0-9'-]{3,}", query or "")
        if t.casefold() not in _STOPWORDS
    ]
    if not tokens or not text:
        return None
    folded = text.casefold()
    # Score each token occurrence by how many other tokens appear nearby
    best_pos: int | None = None
    best_score = -1
    window = 4000
    for tok in tokens:
        needle = tok.casefold()
        start = 0
        while True:
            idx = folded.find(needle, start)
            if idx < 0:
                break
            lo = max(0, idx - window // 2)
            hi = min(len(folded), idx + window // 2)
            region = folded[lo:hi]
            score = sum(1 for other in tokens if other.casefold() in region)
            if score > best_score:
                best_score = score
                best_pos = idx
            start = idx + max(1, len(needle))
    return best_pos
