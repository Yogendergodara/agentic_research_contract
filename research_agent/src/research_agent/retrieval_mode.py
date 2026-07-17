"""RETRIEVAL_MODE classification — parse from brief or infer deterministically.

Modes:
  1 — No retrieval (LLM answers directly)
  2 — Targeted retrieval (1–2 searches)
  3 — Full research pipeline
"""

from __future__ import annotations

import re

from research_agent.query_routing import (
    _ANALYTICAL_STATUTE_RE,
    _DEFINITION_RE,
    _SECTION_RE,
    parse_statute_reference,
)

_RETRIEVAL_MODE_RE = re.compile(r"RETRIEVAL_MODE:\s*([123])\b", re.IGNORECASE)

_TELL_ME_ABOUT_RE = re.compile(
    r"\b(tell\s+me\s+about|what\s+is|define|definition\s+of|meaning\s+of|explain|where\s+is)\b",
    re.IGNORECASE,
)
_EXACT_PROVISION_RE = re.compile(
    r"\b(exactly|exact\s+wording|verbatim|what\s+does\s+.+\s+say)\b",
    re.IGNORECASE,
)
_CURRENT_STATUS_RE = re.compile(
    r"\b("
    r"in\s+force\b"
    r"|currently\s+(?:in\s+force|active|applicable|enforced)"
    r"|current\s+(?:status|position|guideline|regulation|circular)"
    r"|right\s+now\b"
    r"|as\s+of\s+(?:today|now)"
    r"|is\s+.+\s+(?:still\s+)?in\s+force"
    r")\b",
    re.IGNORECASE,
)
_NAMED_PERSON_STATUS_RE = re.compile(
    r"\b(conviction|convicted|bail|arrest|arrested|acquittal|acquitted)\b",
    re.IGNORECASE,
)
_ONGOING_CASE_RE = re.compile(
    r"\b(case|proceeding|trial|hearing|petition|appeal)\b",
    re.IGNORECASE,
)
_REGULATOR_RE = re.compile(
    r"\b(rbi|sebi|cci|mca|meity|irdai|trai)\b",
    re.IGNORECASE,
)
_REGULATORY_RATE_RE = re.compile(
    r"\b("
    r"crr|slr|repo\s+rate|mclr|gst|tds|fdi|solvency|threshold|"
    r"cash\s+reserve|statutory\s+liquidity|"
    r"court\s*-?\s*fee|court-fees|stamp\s+duty|rera|"
    r"interest\s+rate|interest\s+under"
    r")\b",
    re.IGNORECASE,
)
_MODE3_EXPLICIT_RE = re.compile(
    r"\b("
    r"research\b"
    r"|analyze\s+in\s+detail\b"
    r"|comprehensive\s+review\b"
    r"|detailed\s+analysis\b"
    r"|legal\s+(?:risk\s+)?memo\b"
    r"|draft\s+(?:a\s+)?(?:legal\s+)?(?:memo|report)\b"
    r"|identify\s+all\s+legal\s+risks\b"
    r")\b",
    re.IGNORECASE,
)

# Drafting a clause/checklist is Mode 2 research + draft writer — not a full memo.
_DRAFT_ARTIFACT_RE = re.compile(
    r"\b("
    r"draft\s+(?:a\s+|an\s+|the\s+)?(?:\w+\s+){0,3}"
    r"(?:clause|checklist|agreement|indemnit\w*|force\s+majeure)|"
    r"sample\s+(?:clause|wording)|"
    r"due\s+diligence\s+checklist|"
    r"dd\s+checklist|"
    r"indemnification\s+clause|force\s+majeure\s+clause"
    r")\b",
    re.IGNORECASE,
)
_MULTI_FRAMEWORK_RE = re.compile(
    r"\b("
    r"dpdp|fema|pmla|companies\s+act|ibc|gst|sebi|rbi|"
    r"arbitration\s+act|contract\s+act|labour|employment"
    r")\b",
    re.IGNORECASE,
)
_GENERAL_SECTION_DESCRIPTION_RE = re.compile(
    r"\b(tell\s+me\s+about|what\s+is)\b.+\bsection\s+\d+",
    re.IGNORECASE,
)


def parse_retrieval_mode(brief: str) -> int | None:
    """Extract RETRIEVAL_MODE from brief text, if present."""
    if not brief:
        return None
    match = _RETRIEVAL_MODE_RE.search(brief)
    if not match:
        return None
    return int(match.group(1))


def _haystack(user_query: str, brief: str) -> str:
    return f"{user_query or ''}\n{brief or ''}".strip()


def _count_frameworks(text: str) -> int:
    return len(set(_MULTI_FRAMEWORK_RE.findall(text.lower())))


def _force_mode2(text: str) -> bool:
    """Override rules that force MODE 2 even when query looks definitional."""
    if _DRAFT_ARTIFACT_RE.search(text):
        return True
    if _CURRENT_STATUS_RE.search(text):
        return True
    if _REGULATORY_RATE_RE.search(text) and re.search(
        r"\b(current|latest|what\s+is|set\s+by)\b",
        text,
        re.IGNORECASE,
    ):
        return True
    if _REGULATOR_RE.search(text) and re.search(
        r"\b(current|latest|what\s+is|set\s+by|rate|limit|threshold|cap)\b",
        text,
        re.IGNORECASE,
    ):
        return True
    if _NAMED_PERSON_STATUS_RE.search(text) and not _TELL_ME_ABOUT_RE.search(text):
        return True
    if _REGULATOR_RE.search(text) and _CURRENT_STATUS_RE.search(text):
        return True
    statute_ref = parse_statute_reference(text)
    if statute_ref and _EXACT_PROVISION_RE.search(text):
        return True
    if _ONGOING_CASE_RE.search(text) and re.search(
        r"\b(status|update|latest|current)\b", text, re.IGNORECASE
    ):
        return True
    return False


def _force_mode3(text: str) -> bool:
    """Override rules that force MODE 3."""
    if _MODE3_EXPLICIT_RE.search(text):
        return True
    if _count_frameworks(text) >= 3:
        return True
    if _ANALYTICAL_STATUTE_RE.search(text) and parse_statute_reference(text):
        return True
    if re.search(
        r"\b(legal\s+risks?|obligations?|compliance|m&a|acquir|investment|joint\s+venture)\b",
        text,
        re.IGNORECASE,
    ) and _count_frameworks(text) >= 2:
        return True
    return False


def infer_retrieval_mode_fallback(user_query: str = "", brief: str = "") -> int:
    """Deterministic MODE inference when the brief omits RETRIEVAL_MODE."""
    text = _haystack(user_query, brief)
    text_lower = text.lower()

    if _force_mode3(text):
        return 3
    if _force_mode2(text):
        return 2

    if _DEFINITION_RE.search(text) or _TELL_ME_ABOUT_RE.search(text):
        if parse_statute_reference(text):
            if _GENERAL_SECTION_DESCRIPTION_RE.search(text) and not _EXACT_PROVISION_RE.search(text):
                return 1
            if _ANALYTICAL_STATUTE_RE.search(text):
                return 3
            if _EXACT_PROVISION_RE.search(text):
                return 2
            return 1
        return 1

    if parse_statute_reference(text):
        if _ANALYTICAL_STATUTE_RE.search(text):
            return 3
        if _EXACT_PROVISION_RE.search(text):
            return 2
        return 2

    if re.search(r"\b(jurisprudence|analyze|analysis|assess|evaluate)\b", text_lower):
        return 3

    if re.search(r"\bcite\b", text_lower):
        return 2

    return 3


def resolve_retrieval_mode(brief: str = "", user_query: str = "") -> int:
    """Parse RETRIEVAL_MODE from brief; fall back to deterministic inference.

    The deterministic force rules act as a FLOOR over the LLM-written mode:
    a brief that says MODE 1 for "quote section X exactly" or "current repo
    rate" would answer from model memory precisely where retrieval is
    mandatory, and which mode the brief-writer picks varies by model.
    """
    parsed = parse_retrieval_mode(brief)
    # Floor from the USER QUERY only: briefs routinely contain trigger words
    # ("Research current RBI repo rate...") that would over-escalate the mode.
    floor = (
        3 if _force_mode3(user_query or "") else 2 if _force_mode2(user_query or "") else 1
    )
    if parsed is not None:
        return max(parsed, floor)
    return infer_retrieval_mode_fallback(user_query, brief)
