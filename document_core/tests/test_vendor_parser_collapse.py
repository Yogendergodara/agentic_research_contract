"""VRA-1: collapse redundant vendor contract top-level sections."""

from __future__ import annotations

from uuid import uuid4

from document_core.parser.text_parser import (
    collapse_redundant_top_level_sections,
    parse_text_to_tree,
)
from document_core.schemas.chunk import SectionNode


def _section(
    section_id: str,
    *,
    title: str = "",
    text: str = "Section body with duties.",
) -> SectionNode:
    return SectionNode(
        section_id=section_id,
        section_path=section_id,
        title=title,
        level=1,
        text=text,
        children=[],
    )


def test_collapse_drops_title_slug_catch_all() -> None:
    sections = [
        _section(
            "software_support_agreement",
            title="SOFTWARE SUPPORT AGREEMENT",
            text="Short header-only agreement title block.",
        ),
        _section(
            "1",
            title="Definitions",
            text="Defined terms shall have the meanings set forth herein.",
        ),
        _section(
            "2",
            title="Term",
            text="This Agreement shall remain in effect for one (1) year.",
        ),
    ]
    collapsed = collapse_redundant_top_level_sections(
        sections,
        document_title="Software Support Agreement",
    )
    ids = {node.section_id for node in collapsed}
    assert "software_support_agreement" not in ids
    assert ids == {"1", "2"}


def test_collapse_drops_header_only_preamble_when_numbered_exist() -> None:
    sections = [
        _section("preamble", title="Preamble", text="This is a short intro only."),
        _section("1", title="Services", text="Vendor shall provide support services."),
        _section("2", title="Fees", text="Customer must pay all fees within thirty days."),
    ]
    collapsed = collapse_redundant_top_level_sections(sections)
    ids = {node.section_id for node in collapsed}
    assert "preamble" not in ids
    assert "1" in ids and "2" in ids


def test_collapse_keeps_substantive_preamble() -> None:
    long_body = (
        "Receiving Party shall maintain confidentiality and must implement "
        "reasonable safeguards for all Confidential Information received under this Agreement."
    )
    sections = [
        _section("preamble", title="Preamble", text=long_body),
        _section("1", title="Services", text="Vendor shall provide support services."),
        _section("2", title="Fees", text="Customer must pay all fees within thirty days."),
    ]
    collapsed = collapse_redundant_top_level_sections(sections)
    ids = {node.section_id for node in collapsed}
    assert "preamble" in ids


def test_parse_text_to_tree_applies_collapse_on_vendor_like_doc() -> None:
    raw = """
SOFTWARE SUPPORT AGREEMENT

This Agreement is entered into between the parties.

1. Definitions
Capitalized terms shall have the meanings set forth in this Section 1.

2. Term and Termination
Either party may terminate this Agreement upon fifteen (15) days written notice.

3. Limitation of Liability
Vendor's total liability shall not exceed fees paid in the prior twelve months.
""".strip()
    tree = parse_text_to_tree(
        document_id=uuid4(),
        title="Software Support Agreement",
        text=raw,
    )
    top_ids = {node.section_id for node in tree.sections}
    assert "software_support_agreement" not in top_ids
    assert len(top_ids) >= 3
    assert "1" in top_ids
