"""P0-6: recall-expanded categories must never enter strict gates."""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "document_core"
REVIEW_ROOT = Path(__file__).resolve().parents[2] / "review" / "review_agent" / "review_agent"


STRICT_GATE_FILES = (
    REVIEW_ROOT / "services" / "retrieval_relevance.py",
    REVIEW_ROOT / "services" / "policy_coverage.py",
)


def _source(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_strict_gates_do_not_reference_expanded_categories() -> None:
    for path in STRICT_GATE_FILES:
        source = _source(path)
        assert "categories_expanded" not in source, path


def test_ingest_does_not_merge_expanded_into_categories() -> None:
    ingest = _source(ROOT / "services" / "ingest.py")
    tree = ast.parse(ingest)
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            targets = [ast.unparse(t) for t in node.targets]
            if any("categories_expanded" in target for target in targets):
                assigned = ast.unparse(node.value)
                assert "categories" not in assigned or "categories_expanded" in assigned
        if isinstance(node, ast.Call):
            for keyword in node.keywords:
                if keyword.arg == "categories":
                    value = ast.unparse(keyword.value)
                    assert "categories_expanded" not in value


def test_taxonomy_has_no_silent_parent_backfill_api() -> None:
    taxonomy = _source(ROOT / "schemas" / "taxonomy.py")
    assert "expand_categories" not in taxonomy
    assert "categories_expanded" not in taxonomy
