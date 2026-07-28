"""Boilerplate obligation detection (Phase R1) + hard/soft title tokens (Xec A0/A2)."""

from __future__ import annotations

import re

from review_agent.services.obligation_dedupe import obligation_has_substantive_duties
from review_agent.services.section_gap_status import (
    is_boilerplate_title_text,
    normalize_section_title,
)

BOILERPLATE_OBLIGATION_TYPES = frozenset({
    "counterparts",
    "signatures",
    "boilerplate",
})

# Soft types: often playbook-substantive — counsel triage, not auto-keep-skip (DA-1).
SOFT_BOILERPLATE_TITLE_TOKENS = frozenset({
    "governing_law",
    "notices",
    "entire_agreement",
    "assignment",
})

# Hard types: intentional compare skip by default.
HARD_BOILERPLATE_TITLE_TOKENS = frozenset({
    "counterparts",
    "signatures",
    "boilerplate",
    "severability",
    "waiver",
    "headings",
    "preamble",
    "recitals",
    "definitions",
    "interpretation",
    "parties",
    "purpose",
    "background",
    "amendments",
    "electronic_signatures",
    "general_provisions",
})

# Legacy alias used by obligation extract (includes severability as soft-duty check).
_SOFT_BOILERPLATE_TYPES = frozenset(
    {*SOFT_BOILERPLATE_TITLE_TOKENS, "severability"}
)

_TITLE_TOKEN_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("governing_law", re.compile(r"^governing law\b", re.IGNORECASE)),
    ("notices", re.compile(r"^notices?\b|^notice provisions?\b", re.IGNORECASE)),
    ("entire_agreement", re.compile(r"^entire agreement\b", re.IGNORECASE)),
    ("assignment", re.compile(r"^assignment\b", re.IGNORECASE)),
    ("severability", re.compile(r"^severability\b", re.IGNORECASE)),
    ("waiver", re.compile(r"^waivers?\b", re.IGNORECASE)),
    ("counterparts", re.compile(r"^counterparts?\b", re.IGNORECASE)),
    ("signatures", re.compile(r"^signatures?\b|^execution\b", re.IGNORECASE)),
    ("electronic_signatures", re.compile(r"^electronic signatures?\b", re.IGNORECASE)),
    ("definitions", re.compile(r"^definitions?\b", re.IGNORECASE)),
    ("interpretation", re.compile(r"^interpretation\b", re.IGNORECASE)),
    ("parties", re.compile(r"^parties\b|^party\b", re.IGNORECASE)),
    ("purpose", re.compile(r"^purpose\b", re.IGNORECASE)),
    ("background", re.compile(r"^background\b|^recitals?\b|^preamble\b", re.IGNORECASE)),
    ("preamble", re.compile(r"^preamble\b", re.IGNORECASE)),
    ("recitals", re.compile(r"^recitals?\b", re.IGNORECASE)),
    ("amendments", re.compile(r"^amendments?\b", re.IGNORECASE)),
    ("headings", re.compile(r"^headings?\b", re.IGNORECASE)),
    ("general_provisions", re.compile(r"^general provisions?\b", re.IGNORECASE)),
    ("boilerplate", re.compile(r"^boilerplate\b", re.IGNORECASE)),
)


def infer_boilerplate_title_token(section_title: str) -> str:
    """Normalized type token from section title (DA-7: not exact title strings)."""
    normalized = normalize_section_title(section_title)
    if not normalized:
        return ""
    for token, pattern in _TITLE_TOKEN_PATTERNS:
        if pattern.search(normalized):
            return token
    return ""


def infer_obligation_boilerplate(
    *,
    text: str,
    section_title: str,
    obligation_type: str = "",
) -> bool:
    otype = (obligation_type or "").strip().lower()
    if otype in BOILERPLATE_OBLIGATION_TYPES:
        return True
    if otype in _SOFT_BOILERPLATE_TYPES and obligation_has_substantive_duties(text):
        return False
    if otype in _SOFT_BOILERPLATE_TYPES and not obligation_has_substantive_duties(text):
        return True
    title = normalize_section_title(section_title)
    lowered = f"{title} {text}".lower()
    if ("governing law" in lowered or "jurisdiction" in title.lower()) and obligation_has_substantive_duties(text):
        return False
    return is_boilerplate_title_text(section_title, text)


def section_title_is_boilerplate(section_title: str) -> bool:
    title = normalize_section_title(section_title)
    if "governing law" in title.lower() or "dispute" in title.lower():
        return False
    return is_boilerplate_title_text(section_title, "")
