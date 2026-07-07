"""Parser + fixture checks for VRA vendor suite (no LLM)."""

from __future__ import annotations

import json
from pathlib import Path
from uuid import uuid4

from document_core.parser.text_parser import parse_text_to_tree

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "fixtures" / "vra"


def _load_manifest(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def test_ssa_fixture_parses_to_eight_sections() -> None:
    manifest = _load_manifest("ssa_e2e.json")
    text = (FIXTURES / manifest["contract_path"]).read_text(encoding="utf-8")
    tree = parse_text_to_tree(
        document_id=uuid4(),
        title=manifest["contract_title"],
        text=text,
    )
    ids = {node.section_id for node in tree.sections}
    assert len(tree.sections) == 8
    assert "software_support_agreement" not in ids
    assert ids == {str(i) for i in range(1, 9)}


def test_vsa_fixture_parses_many_sections_not_single_blob() -> None:
    manifest = _load_manifest("vsa_e2e.json")
    text = (FIXTURES / manifest["contract_path"]).read_text(encoding="utf-8")
    tree = parse_text_to_tree(
        document_id=uuid4(),
        title=manifest["contract_title"],
        text=text,
    )
    ids = {node.section_id for node in tree.sections}
    assert len(tree.sections) >= 15
    assert "vendor_services_agreement" not in ids
    assert "preamble" not in ids or len(tree.sections) > 1


def test_suite_manifest_policy_files_exist() -> None:
    for manifest_name in ("ssa_e2e.json", "vsa_e2e.json"):
        manifest = _load_manifest(manifest_name)
        for policy in manifest["policies"]:
            path = FIXTURES / policy["path"]
            assert path.is_file(), f"missing policy fixture {path}"
            assert len(path.read_text(encoding="utf-8").strip()) > 100
