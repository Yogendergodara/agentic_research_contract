"""Query-time category expansion (Phase A IDX-2 design spike).

Default OFF. Strict relevance gates must never read expanded categories.
Prefer query-time expansion over storing expanded tags on chunks.
"""

from __future__ import annotations

from typing import Iterable

# Versioned map — bump EXPANSION_MAP_VERSION when changing entries.
EXPANSION_MAP_VERSION = "1.0"

# specific → expanded parents (recall-only)
DEFAULT_EXPANSION_MAP: dict[str, tuple[str, ...]] = {
    "encryption": ("security",),
    "access_control": ("security",),
    "breach_notification": ("incident_reporting", "privacy"),
    "fees": ("payment",),
    "service_credit": ("sla", "payment"),
}


def expand_categories(
    categories: Iterable[str],
    *,
    enabled: bool = False,
    expansion_map: dict[str, tuple[str, ...]] | None = None,
) -> list[str]:
    """Return unique categories, optionally unioned with recall-only expansions."""
    base = [str(c).strip() for c in categories if str(c).strip()]
    if not enabled:
        return list(dict.fromkeys(base))
    mapping = expansion_map or DEFAULT_EXPANSION_MAP
    out: list[str] = []
    for cat in base:
        out.append(cat)
        out.extend(mapping.get(cat, ()))
    return list(dict.fromkeys(out))


def expansion_map_fingerprint(
    expansion_map: dict[str, tuple[str, ...]] | None = None,
) -> dict[str, str | int]:
    mapping = expansion_map or DEFAULT_EXPANSION_MAP
    return {
        "expansion_map_version": EXPANSION_MAP_VERSION,
        "entry_count": len(mapping),
    }
