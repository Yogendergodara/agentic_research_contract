"""Ingest-time policy category inference (document_core only)."""

from __future__ import annotations

import re

from document_core.schemas.taxonomy import STANDARD_POLICY_CATEGORIES, normalize_categories
from document_core.services.keyword_registry import (
    BOUNDARY_TOKENS,
    CATEGORY_PHRASES,
    CATEGORY_REGEX,
)

_BOUNDARY_TOKENS = BOUNDARY_TOKENS
_CATEGORY_REGEX = CATEGORY_REGEX
_CATEGORY_PHRASES = CATEGORY_PHRASES


def _phrase_matches(phrase: str, text: str) -> bool:
    if phrase in _BOUNDARY_TOKENS or len(phrase) <= 3:
        return bool(
            re.search(rf"(?<![a-z0-9]){re.escape(phrase)}(?![a-z0-9])", text, re.IGNORECASE)
        )
    return phrase in text


def _match_regex_patterns(text: str, seen: set[str], found: list[str]) -> None:
    for pattern, category in _CATEGORY_REGEX:
        if category in seen:
            continue
        if re.search(pattern, text, re.IGNORECASE):
            seen.add(category)
            found.append(category)


def _match_phrases(text: str, seen: set[str], found: list[str]) -> None:
    lowered = text.lower()
    for phrase, category in _CATEGORY_PHRASES:
        if category in seen:
            continue
        if _phrase_matches(phrase, lowered):
            seen.add(category)
            found.append(category)


def _match_title_tokens(title: str, seen: set[str], found: list[str]) -> None:
    for token in re.split(r"[^a-z0-9]+", title.lower()):
        if not token or token in seen:
            continue
        if not re.search(rf"(?<![a-z0-9]){re.escape(token)}(?![a-z0-9])", title.lower()):
            continue
        for cat in normalize_categories([token]):
            if cat in STANDARD_POLICY_CATEGORIES and cat != "general" and cat not in seen:
                seen.add(cat)
                found.append(cat)


def infer_section_categories_keyword(*, title: str, text: str) -> list[str]:
    """Per-section keyword/phrase infer; returns 1+ categories or ['general']."""
    title_hay = (title or "").strip()
    body_hay = (text or "")[:2000]
    found: list[str] = []
    seen: set[str] = set()

    combined = f"{title_hay} {body_hay}".strip()
    if not combined:
        return ["general"]

    _match_regex_patterns(title_hay, seen, found)
    _match_phrases(title_hay, seen, found)
    _match_title_tokens(title_hay, seen, found)

    _match_regex_patterns(body_hay, seen, found)
    _match_phrases(body_hay, seen, found)

    return found or ["general"]


def _infer_categories(*, title: str, section_texts: list[str]) -> list[str]:
    found: list[str] = []
    seen: set[str] = set()
    bodies = section_texts[:3] if section_texts else [""]
    for section_text in bodies:
        for cat in infer_section_categories_keyword(title=title, text=section_text):
            if cat not in seen:
                seen.add(cat)
                found.append(cat)
    return found or ["general"]


def _explicit_categories(provided: list[str] | None, metadata: dict | None) -> list[str]:
    meta_raw = (metadata or {}).get("categories")
    meta_cats = normalize_categories(meta_raw if isinstance(meta_raw, list) else None)
    if meta_cats and meta_cats != ["general"]:
        return meta_cats
    norm_provided = normalize_categories(provided)
    if norm_provided and norm_provided != ["general"]:
        return norm_provided
    return []


def resolve_ingest_categories(
    *,
    title: str,
    section_texts: list[str],
    provided: list[str] | None,
    metadata: dict | None,
) -> tuple[list[str], dict[str, object]]:
    """Return resolved categories and extra metadata fields for ingest."""
    explicit = _explicit_categories(provided, metadata)
    if explicit:
        return explicit, {}

    inferred = _infer_categories(title=title, section_texts=section_texts)
    extra: dict[str, object] = {"auto_tagged": True}
    return inferred, extra
