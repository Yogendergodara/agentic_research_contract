"""Merge governed/fixture title_aliases into catalog_profile.aliases (B4 enabler).

title_aliases were stored on registry metadata but never joined into the profile
used by catalog_registry / alias match. This merge is additive and idempotent.
"""

from __future__ import annotations

from typing import Any


def normalize_alias_list(values: object) -> list[str]:
    if not isinstance(values, list):
        return []
    out: list[str] = []
    seen: set[str] = set()
    for raw in values:
        alias = str(raw or "").strip()
        if not alias:
            continue
        key = alias.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(alias)
    return out


def merge_title_aliases_into_catalog_profile(
    catalog_profile: dict[str, Any] | None,
    title_aliases: object,
) -> dict[str, Any] | None:
    """Return profile with title_aliases appended to aliases (no duplicates)."""
    aliases = normalize_alias_list(title_aliases)
    if not aliases:
        return catalog_profile
    profile = dict(catalog_profile or {})
    merged = normalize_alias_list([*(profile.get("aliases") or []), *aliases])
    profile["aliases"] = merged
    return profile
