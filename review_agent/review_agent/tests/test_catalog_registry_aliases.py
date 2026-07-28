"""catalog_registry merges metadata title_aliases into entry.aliases."""

from __future__ import annotations

from review_agent.services.catalog_registry import build_catalog_entry


class _Rec:
    def __init__(self, title: str, metadata: dict) -> None:
        self.title = title
        self.document_id = "doc-1"
        self.policy_ref = "ref-1"
        self.metadata = metadata


def test_build_catalog_entry_reads_metadata_title_aliases() -> None:
    entry = build_catalog_entry(
        _Rec(
            "Atlassian Data Processing Addendum",
            {
                "title_aliases": ["Subprocessor Terms"],
                "catalog_profile": {
                    "aliases": ["DPA"],
                    "summary": "DPA",
                    "topics": [],
                },
            },
        )
    )
    assert "DPA" in entry.aliases
    assert "Subprocessor Terms" in entry.aliases
    assert entry.aliases[0] == "Atlassian Data Processing Addendum"
