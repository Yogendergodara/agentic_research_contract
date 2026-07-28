"""Phase A A3/A4 contract tests — expanded categories stay recall-only."""

from __future__ import annotations

import ast
from pathlib import Path

from document_core.services.category_expansion import expand_categories
from document_core.services.keyword_registry import keyword_registry_hash

ROOT = Path(__file__).resolve().parents[1] / "document_core"
REVIEW = Path(__file__).resolve().parents[2] / "review" / "review_agent" / "review_agent"


def test_relevance_gate_ignores_categories_expanded() -> None:
    source = (REVIEW / "services" / "retrieval_relevance.py").read_text(encoding="utf-8")
    assert "categories_expanded" not in source


def test_expanded_does_not_trigger_privacy_fence_in_relevance() -> None:
    source = (REVIEW / "services" / "retrieval_relevance.py").read_text(encoding="utf-8")
    assert "use_categories_expanded" not in source


def test_ingest_does_not_merge_expanded_into_categories() -> None:
    ingest = (ROOT / "services" / "ingest.py").read_text(encoding="utf-8")
    tree = ast.parse(ingest)
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            for keyword in node.keywords:
                if keyword.arg == "categories":
                    assert "expand_categories" not in ast.unparse(keyword.value)


def test_expand_only_when_flagged() -> None:
    assert expand_categories(["fees"], enabled=False) == ["fees"]
    assert expand_categories(["fees"], enabled=True) == ["fees", "payment"]


def test_keyword_registry_hash_stable() -> None:
    assert len(keyword_registry_hash()) == 64
    assert keyword_registry_hash() == keyword_registry_hash()


def test_a4_commercial_terms_map_payment() -> None:
    from document_core.services.metadata_at_ingest import infer_section_categories_keyword

    cats = infer_section_categories_keyword(
        title="Fees Schedule",
        text="All fees, charges, and refunds are due on the milestone date.",
    )
    assert "payment" in cats
