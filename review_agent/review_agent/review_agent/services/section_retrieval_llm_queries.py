"""Sanitize optional section retrieval queries from obligation extract (SQ-LLM).

Production-safe quality gate: bad/generic queries are rejected so retrieval
falls back to the deterministic meaning/compact/lexical builders.
"""

from __future__ import annotations

import re
from uuid import UUID

_TOKEN_RE = re.compile(r"[a-z0-9]{3,}", re.IGNORECASE)
_UUID_RE = re.compile(
    r"(?i)\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b"
)


def sanitize_section_retrieval_queries(
    raw: list[str] | None,
    *,
    section_title: str = "",
    max_queries: int = 3,
    max_chars: int = 120,
    min_chars: int = 12,
    min_tokens: int = 3,
) -> tuple[list[str], int]:
    """Return (accepted_queries, rejected_count). Never raises."""
    if not raw:
        return [], 0
    title_norm = " ".join((section_title or "").lower().split())
    accepted: list[str] = []
    rejected = 0
    seen: set[str] = set()
    for item in raw:
        text = " ".join(str(item or "").split()).strip()
        if not text:
            rejected += 1
            continue
        if len(text) < min_chars or len(text) > max_chars:
            rejected += 1
            continue
        if _UUID_RE.search(text):
            rejected += 1
            continue
        try:
            UUID(text)
            rejected += 1
            continue
        except ValueError:
            pass
        tokens = _TOKEN_RE.findall(text)
        if len(tokens) < min_tokens:
            rejected += 1
            continue
        norm = text.lower()
        if title_norm and norm == title_norm:
            rejected += 1
            continue
        if norm in seen:
            rejected += 1
            continue
        seen.add(norm)
        accepted.append(text)
        if len(accepted) >= max(1, int(max_queries)):
            break
    # Count extras beyond max as rejected if we stopped early with remaining raw
    return accepted, rejected


_EXTRACT_RETRIEVAL_QUERIES_SYSTEM_BLOCK = """
### Optional retrieval_queries (same JSON object per section)
Also return `retrieval_queries`: 0–3 multi-word phrases for semantic search against *policy* text for this section.
- Phrases should reflect what a governing policy would say (not a paste of the contract).
- No document IDs, UUIDs, or policy_ref values.
- Boilerplate / no policy domain → use [].
- Do not drop or weaken obligation fields to make room for queries.
""".strip()
