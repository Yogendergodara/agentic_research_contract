"""VRA-2: structure confidence inference for contract parser."""

from __future__ import annotations

from document_core.schemas.chunk import ChunkRole, DocumentKind, IndexedChunk, StructureConfidence
from review_agent.graph.nodes import _infer_structure_confidence


def _chunk(section_id: str, text: str) -> IndexedChunk:
    from uuid import UUID

    return IndexedChunk(
        chunk_id=section_id,
        document_id=UUID("00000000-0000-0000-0000-000000000001"),
        tenant_id="t1",
        kind=DocumentKind.CONTRACT,
        chunk_role=ChunkRole.PARENT,
        section_id=section_id,
        section_path=section_id,
        title=section_id,
        text=text,
    )


def test_infer_structure_confidence_high_for_multi_section_contract() -> None:
    sections = [_chunk(str(idx), "body " * 40) for idx in range(1, 9)]
    assert _infer_structure_confidence(sections) == StructureConfidence.HIGH


def test_infer_structure_confidence_low_for_single_blob() -> None:
    sections = [_chunk("preamble", "x" * 4000)]
    assert _infer_structure_confidence(sections) == StructureConfidence.LOW
