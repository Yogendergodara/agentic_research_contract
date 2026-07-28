"""Phase B1 — deterministic compact concept query builder (flag default OFF).

No LLM. Family-allowlisted nouns to avoid PLAYBOOK-B self-harm in the query string.
"""

from __future__ import annotations

import re
from typing import Any

from document_core.schemas.chunk import IndexedChunk
from document_core.schemas.taxonomy import normalize_categories
from review_agent.config import ReviewSettings
from review_agent.schemas.section_classify import SectionCategoryResult
from review_agent.services.named_policy_routing import extract_named_policy_title_keys

_TOKEN_RE = re.compile(r"[a-z0-9]{3,}", re.IGNORECASE)
_MODAL_RE = re.compile(
    r"(?i)\b(?:shall|must|will\s+not|may\s+not|agrees\s+to|required\s+to)\b"
)
_QUANTITY_RE = re.compile(
    r"(?i)(?:\$[\d,]+(?:\.\d+)?|\d+(?:\.\d+)?\s*%|\d+\s*(?:business\s+)?(?:days?|hours?))"
)

_COMMERCIAL_CATS = frozenset(
    {
        "payment",
        "fees",
        "indemnity",
        "liability",
        "termination",
        "warranty",
        "governing_law",
        "insurance",
        "procurement",
        "vendor_due_diligence",
        "audit",
        "force_majeure",
    }
)
_PRIVACY_CATS = frozenset(
    {
        "privacy",
        "data_subject_rights",
        "data_retention",
        "secure_deletion",
        "cross_border_transfer",
    }
)
_SECURITY_CATS = frozenset(
    {"security", "vendor_security", "access_control", "encryption"}
)
_INCIDENT_CATS = frozenset(
    {
        "incident_reporting",
        "breach_notification",
        "records_management",
        "business_continuity",
    }
)

_NOUNS_BY_FAMILY: dict[str, frozenset[str]] = {
    "commercial": frozenset(
        {
            "liability",
            "indemnity",
            "payment",
            "fees",
            "termination",
            "warranty",
            "damages",
            "governing law",
            "force majeure",
            "insurance",
            "audit",
        }
    ),
    "privacy": frozenset(
        {
            "privacy",
            "personal data",
            "data subject",
            "retention",
            "deletion",
            "cross-border",
            "processing",
        }
    ),
    "security": frozenset(
        {
            "security",
            "access control",
            "encryption",
            "vulnerability",
        }
    ),
    "incident": frozenset(
        {
            "incident",
            "breach",
            "notification",
            "continuity",
        }
    ),
    "general": frozenset(),
}

_TITLE_FAMILY_HINTS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("commercial", re.compile(r"force\s+majeure|payment|indemn|liabilit|terminat|warrant", re.I)),
    ("privacy", re.compile(r"privacy|personal\s+data|data\s+subject|retention", re.I)),
    ("security", re.compile(r"security|access\s+control|encrypt", re.I)),
    ("incident", re.compile(r"incident|breach|notification", re.I)),
)


class PhaseBEvalArmUnsafe(ValueError):
    """Raised when compact precision claims would be contaminated by MF filter-kill."""


def resolve_section_family(categories: list[str], title: str) -> str:
    """Map section categories/title to a single family for noun allowlisting."""
    specific = {c for c in normalize_categories(categories) if c != "general"}
    if specific & _COMMERCIAL_CATS:
        return "commercial"
    if specific & _PRIVACY_CATS:
        return "privacy"
    if specific & _SECURITY_CATS:
        return "security"
    if specific & _INCIDENT_CATS:
        return "incident"
    for family, pattern in _TITLE_FAMILY_HINTS:
        if pattern.search(title or ""):
            return family
    return "general"


def assert_phase_b_eval_arm_safe(cfg: ReviewSettings) -> None:
    """Fail loud: compact ON + meaning-first ON without B1b keeps-filter → reject arm."""
    if (
        cfg.retrieval_compact_concept_query_enabled
        and cfg.retrieval_meaning_first_enabled
        and not cfg.retrieval_meaning_first_keeps_category_filter
    ):
        raise PhaseBEvalArmUnsafe(
            "compact_concept_query with meaning_first ON requires "
            "retrieval_meaning_first_keeps_category_filter=True "
            "(or disable meaning_first) for a precision arm"
        )


def _dedupe_append(parts: list[str], seen: set[str], value: str) -> None:
    cleaned = " ".join((value or "").split()).strip()
    if not cleaned:
        return
    key = cleaned.casefold()
    if key in seen:
        return
    seen.add(key)
    parts.append(cleaned)


def _lead_window(text: str, max_chars: int = 400) -> str:
    return (text or "")[: max(0, max_chars)]


def _extract_modal_spans(haystack: str, *, max_spans: int = 2) -> list[str]:
    tokens = haystack.split()
    if not tokens:
        return []
    # Rebuild with positions via regex on original
    spans: list[str] = []
    for match in _MODAL_RE.finditer(haystack):
        start = match.start()
        # ±6 tokens around modal match
        prefix = haystack[:start]
        prefix_tokens = prefix.split()
        idx = len(prefix_tokens)
        left = max(0, idx - 6)
        # approximate right via remaining text
        after = haystack[match.end() :].split()
        chunk_tokens = prefix_tokens[left:] + [match.group(0)] + after[:6]
        span = " ".join(chunk_tokens[:13]).strip()
        if span:
            spans.append(span)
        if len(spans) >= max_spans:
            break
    return spans


def _extract_family_nouns(haystack: str, family: str, *, max_nouns: int = 6) -> list[str]:
    allow = _NOUNS_BY_FAMILY.get(family, frozenset())
    if not allow:
        return []
    lowered = haystack.casefold()
    found: list[str] = []
    # Longer phrases first
    for noun in sorted(allow, key=len, reverse=True):
        if noun.casefold() in lowered:
            found.append(noun)
        if len(found) >= max_nouns:
            break
    return found


def _title_token_share(title: str, query: str) -> float:
    title_tokens = {t.casefold() for t in _TOKEN_RE.findall(title or "")}
    query_tokens = [t.casefold() for t in _TOKEN_RE.findall(query or "")]
    if not query_tokens:
        return 0.0
    hits = sum(1 for t in query_tokens if t in title_tokens)
    return hits / len(query_tokens)


def is_title_heavy_query(title: str, query: str) -> bool:
    """True when ≥50% of query tokens appear in the section title."""
    return _title_token_share(title, query) >= 0.50


def build_compact_concept_query(
    section: IndexedChunk,
    classification: SectionCategoryResult,
    cfg: ReviewSettings,
) -> tuple[str, dict[str, Any]]:
    """Build ≤max_chars deterministic concept query. Returns (query, meta)."""
    max_chars = max(40, int(cfg.retrieval_compact_concept_query_max_chars))
    title = (section.title or section.section_id or "").strip()
    body = (section.text or "").strip()
    lead = _lead_window(body, 400)
    categories = list(classification.categories or [])
    family = resolve_section_family(categories, title)

    parts: list[str] = []
    seen: set[str] = set()
    parts_used: list[str] = []

    # 1. Title
    title_part = title if len(title) <= 80 else title[:80].rstrip()
    if title_part:
        _dedupe_append(parts, seen, title_part)
        parts_used.append("title")

    # 2. Taxonomy
    for cat in normalize_categories(categories):
        if cat == "general":
            continue
        _dedupe_append(parts, seen, cat.replace("_", " "))
    terms = list(classification.query_terms or [])
    for term in terms[:2]:
        if term and term.casefold() not in title.casefold():
            _dedupe_append(parts, seen, term)
    if any(p for p in parts if p != title_part):
        parts_used.append("taxonomy")

    # 3–4. Modals + family nouns from title + lead only
    scan = f"{title}\n{lead}"
    modals = _extract_modal_spans(scan, max_spans=2)
    for span in modals:
        _dedupe_append(parts, seen, span)
    if modals:
        parts_used.append("modal")

    nouns = _extract_family_nouns(scan, family, max_nouns=6)
    for noun in nouns:
        _dedupe_append(parts, seen, noun)
    if nouns:
        parts_used.append("noun")

    # 5. Named policy keys
    keys = extract_named_policy_title_keys(body or title)
    for key in keys:
        _dedupe_append(parts, seen, key)
    if keys:
        parts_used.append("named_policy")

    # 6. Quantities
    quantities = _QUANTITY_RE.findall(scan)[:3]
    for qty in quantities:
        _dedupe_append(parts, seen, qty.strip())
    if quantities:
        parts_used.append("quantity")

    joined = " | ".join(parts).strip()
    if not joined:
        fallback = title or (terms[0] if terms else "") or (section.section_id or "")
        joined = fallback.strip()
        parts_used = ["fallback"]

    query = joined[:max_chars].strip()
    meta: dict[str, Any] = {
        "query_builder": "compact_v1",
        "compact_family": family,
        "compact_parts_used": parts_used,
        "compact_query_chars": len(query),
    }
    return query, meta
