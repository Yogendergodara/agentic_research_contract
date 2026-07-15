"""Detect incomplete citations and sentence fragments before delivery."""

from __future__ import annotations

import re

_CONTENT_GAP_PATTERNS = (
    re.compile(r"\bv\.?\s*$", re.MULTILINE),
    re.compile(r"\bvs\.?\s*$", re.MULTILINE),
    re.compile(r"Section\s+\d+(?:\([^)]*)?$", re.MULTILINE),
    re.compile(r"\[[A-Za-z ]{0,20}$"),
    re.compile(r"(?:held that|observed that|ruled that)\s*$", re.IGNORECASE | re.MULTILINE),
    re.compile(r"(?:In|See)\s+[A-Z][A-Za-z]+(?:\s+[A-Z][A-Za-z]+)*\s*$", re.MULTILINE),
)


def detect_content_gaps(text: str) -> list[str]:
    """Return human-readable descriptions of suspicious incomplete fragments."""
    if not text:
        return []
    gaps: list[str] = []
    for pat in _CONTENT_GAP_PATTERNS:
        for match in pat.finditer(text):
            fragment = match.group(0).strip()
            if fragment and fragment not in gaps:
                gaps.append(fragment)
    return gaps


LIST_REPAIR_PROMPT = """\
You are repairing a legal answer that has broken numbered-list items.

Rewrite ONLY the numbered list section(s). Requirements:
- Sequential numbering starting at 1 with NO gaps
- Every item must have complete substantive content — NO placeholders
- Do NOT add new topics or cases not already in the draft
- Keep the same legal substance; fix structure only
- Maximum items: keep only complete items (drop incomplete ones rather than leaving blanks)

Original answer:
{content}

Return the FULL answer with the list section repaired. Keep all other sections unchanged.
"""

CONTENT_GAP_REPAIR_PROMPT = """\
You are repairing incomplete sentences in a legal answer.

The following fragments appear incomplete or cut off:
{gaps}

Rewrite ONLY the affected sentence(s) — complete them fully OR remove the incomplete citation
fragment entirely. Do not invent new case names or section numbers.

Original answer:
{content}

Return the full corrected answer.
"""
