"""B4 — title_aliases merge into catalog_profile (additive, idempotent)."""

from __future__ import annotations

from document_core.services.catalog_alias_merge import (
    merge_title_aliases_into_catalog_profile,
    normalize_alias_list,
)
from document_core.services.policy_sync import policy_sync_input_from_dict


def test_normalize_alias_list_dedupes_case() -> None:
    assert normalize_alias_list(["DPA", "dpa", " ", "Data Processing"]) == [
        "DPA",
        "Data Processing",
    ]


def test_merge_title_aliases_into_empty_profile() -> None:
    profile = merge_title_aliases_into_catalog_profile(None, ["Fees", "Payment Terms"])
    assert profile is not None
    assert profile["aliases"] == ["Fees", "Payment Terms"]


def test_merge_title_aliases_preserves_existing() -> None:
    profile = merge_title_aliases_into_catalog_profile(
        {"aliases": ["Atlassian DPA"], "topics": ["privacy"]},
        ["DPA", "Atlassian DPA"],
    )
    assert profile is not None
    assert profile["aliases"] == ["Atlassian DPA", "DPA"]
    assert profile["topics"] == ["privacy"]


def test_policy_sync_input_from_dict_title_aliases() -> None:
    parsed = policy_sync_input_from_dict(
        {
            "title": "Fees Policy",
            "text": "Customer pays invoices within 30 days.",
            "title_aliases": ["Payment Terms", "Invoices"],
        }
    )
    assert parsed.title_aliases == ["Payment Terms", "Invoices"]
