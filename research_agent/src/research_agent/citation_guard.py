"""Cross-topic citation contamination guard."""

from __future__ import annotations

import re

from research_agent.citation_contaminants import (
    COURT_FEE_CONTAMINANTS,
    FINANCE_CRYPTO_BLOCKLIST,
    KNOWN_CROSS_TOPIC_CASES,
)

# Known prior-topic cases that must not appear in unrelated answers.
_KNOWN_CROSS_TOPIC_CASES = KNOWN_CROSS_TOPIC_CASES

# Finance/crypto contaminant titles — blocked unless query is finance/crypto/NBFC.
_FINANCE_CRYPTO_BLOCKLIST = FINANCE_CRYPTO_BLOCKLIST

_FINANCE_CRYPTO_QUERY_RE = re.compile(
    r"\b(nbfc|loan\s+recovery|muthoot|moneywise|crypto|virtual\s+digital|"
    r"finance\s+company|rbi\s+circular)\b",
    re.IGNORECASE,
)

_TOPIC_ISOLATION_RE = re.compile(
    r"TOPIC_ISOLATION:\s*Do not reference these prior topics.*?:\s*(.+)",
    re.IGNORECASE,
)


def _topics_overlap(current_topic: str, prior_hint: str) -> bool:
    current_words = {w for w in current_topic.lower().split() if len(w) > 3}
    prior_words = {w for w in prior_hint.lower().split() if len(w) > 3}
    return bool(current_words & prior_words)


def guard_citation_scope(brief: str, query: str, content: str) -> str:
    """Remove or flag case names from isolated prior topics when they contaminate the answer."""
    if not content:
        return content

    query_lower = (query or "").lower()
    brief_text = brief or ""

    blocked_tokens: list[str] = list(_KNOWN_CROSS_TOPIC_CASES)
    if not _FINANCE_CRYPTO_QUERY_RE.search(query or ""):
        blocked_tokens.extend(_FINANCE_CRYPTO_BLOCKLIST)
    if not re.search(r"\b(court\s*-?\s*fee|stamp\s+duty|plaint\s+valuation)\b", query or "", re.IGNORECASE):
        blocked_tokens.extend(COURT_FEE_CONTAMINANTS)

    iso_match = _TOPIC_ISOLATION_RE.search(brief_text)
    if iso_match:
        prior_hint = iso_match.group(1).strip()
        if prior_hint and not _topics_overlap(query_lower, prior_hint):
            # Extract capitalized multi-word phrases as likely case/statute names
            for phrase in re.findall(r"[A-Z][a-z]+(?:\s+[A-Z][a-z]+)+", prior_hint):
                blocked_tokens.append(phrase.lower())

    result = content
    for token in blocked_tokens:
        if token in query_lower:
            continue
        if token in result.lower():
            pattern = re.compile(re.escape(token), re.IGNORECASE)
            result = pattern.sub(
                "[prior-topic case removed — not retrieved for this query]",
                result,
            )
    return result
