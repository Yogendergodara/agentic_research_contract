"""Phase A category expansion (query-time, default off)."""

from __future__ import annotations

from document_core.services.category_expansion import expand_categories, expansion_map_fingerprint


def test_expand_disabled_is_identity() -> None:
    assert expand_categories(["fees", "encryption"], enabled=False) == ["fees", "encryption"]


def test_expand_enabled_unions_parents() -> None:
    assert expand_categories(["fees"], enabled=True) == ["fees", "payment"]
    assert "security" in expand_categories(["encryption"], enabled=True)


def test_expansion_fingerprint_stable() -> None:
    fp = expansion_map_fingerprint()
    assert fp["expansion_map_version"] == "1.0"
    assert int(fp["entry_count"]) >= 1
