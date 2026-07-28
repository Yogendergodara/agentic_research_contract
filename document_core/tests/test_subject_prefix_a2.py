"""Phase A A2 subject-prefix + skip-hash behavior."""

from __future__ import annotations

from uuid import uuid4

from document_core.config import DocumentCoreSettings
from document_core.indexer.parent_child import (
    CHUNK_VERSION,
    SUBJECT_PREFIX_VERSION,
    build_parent_child_chunks,
    subject_prefix_from_parent,
)
from document_core.schemas.chunk import DocumentKind, DocumentTree, SectionNode, StructureConfidence
from document_core.store.content_hash import content_hash


def _tree(text: str) -> DocumentTree:
    return DocumentTree(
        document_id=uuid4(),
        title="Payment Policy",
        canonical_text=text,
        sections=[
            SectionNode(
                section_id="3.1",
                section_path="3.1",
                title="Fees and Charges",
                level=1,
                text=text,
            )
        ],
        structure_confidence=StructureConfidence.HIGH,
    )


def test_subject_prefix_extracts_two_sentences() -> None:
    text = "Vendors must pay invoices within thirty days. Late fees apply after the due date. Extra."
    prefix = subject_prefix_from_parent(text)
    assert "thirty days" in prefix
    assert "Late fees" in prefix


def test_subject_prefix_disabled_keeps_legacy_context() -> None:
    text = "Vendors must pay invoices within thirty days. Late fees apply after the due date."
    settings = DocumentCoreSettings(subject_prefix_enabled=False, child_chunk_max_chars=700)
    _, children, _ = build_parent_child_chunks(
        tree=_tree(text),
        tenant_id="t",
        kind=DocumentKind.POLICY,
        metadata={"chunk_version": CHUNK_VERSION},
        settings=settings,
    )
    assert children
    assert children[0].context_text.startswith("3.1 > Fees and Charges")
    assert "subject_prefix" not in (children[0].metadata or {})


def test_subject_prefix_enabled_changes_context_and_metadata() -> None:
    text = "Vendors must pay invoices within thirty days. Late fees apply after the due date."
    settings = DocumentCoreSettings(subject_prefix_enabled=True, child_chunk_max_chars=700)
    _, children, _ = build_parent_child_chunks(
        tree=_tree(text),
        tenant_id="t",
        kind=DocumentKind.POLICY,
        metadata={"chunk_version": CHUNK_VERSION},
        settings=settings,
    )
    assert children
    assert "thirty days" in (children[0].context_text or "")
    assert children[0].metadata.get("subject_prefix_version") == SUBJECT_PREFIX_VERSION
    assert children[0].text.startswith("Vendors")  # text field not prefixed


def test_subject_prefix_version_changes_content_hash() -> None:
    body = "canonical policy body"
    h1 = content_hash(body, {"chunk_version": CHUNK_VERSION, "categories": ["payment"]})
    h2 = content_hash(
        body,
        {
            "chunk_version": CHUNK_VERSION,
            "categories": ["payment"],
            "subject_prefix_version": SUBJECT_PREFIX_VERSION,
        },
    )
    assert h1 != h2
