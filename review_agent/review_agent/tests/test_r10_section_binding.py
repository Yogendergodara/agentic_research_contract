"""Wave 5b R10 — section binding canonicalize (hit-local + store-local)."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from document_core.schemas.chunk import (
    ChunkRole,
    DocumentKind,
    GroundingCheckResult,
    IndexedChunk,
    RetrievalHit,
)
from document_core.schemas.compliance import ComplianceFinding, ComplianceStatus, Severity
from review_agent.config import ReviewSettings
from review_agent.services.grounding_quote import (
    _FindingGroundState,
    _QuoteSideState,
    finalize_grounded_finding,
    verify_quote_with_repair,
)
from review_agent.services.obligation_compare_llm import (
    _maybe_resolve_policy_section_from_hits,
    _resolve_policy_text,
)
from review_agent.schemas.obligation_compare import ObligationCompareItem
from review_agent.services.section_binding import (
    min_resolve_quote_chars,
    resolve_section_from_hits,
    resolve_section_from_store,
)


def _parent(
    *,
    doc_id,
    section_id: str,
    text: str,
) -> IndexedChunk:
    return IndexedChunk(
        chunk_id=f"p-{section_id}",
        document_id=doc_id,
        tenant_id="demo",
        kind=DocumentKind.POLICY,
        chunk_role=ChunkRole.PARENT,
        section_id=section_id,
        section_path=section_id,
        title=section_id,
        text=text,
    )


def _hit(parent: IndexedChunk, score: float = 0.9) -> RetrievalHit:
    return RetrievalHit(parent_chunk=parent, score=score)


def test_min_resolve_quote_chars_floor():
    assert min_resolve_quote_chars(12) == 20
    assert min_resolve_quote_chars(40) == 40


def test_hit_local_exact_section_no_remap():
    doc = uuid4()
    quote = "All Company Information shall be protected against unauthorized access."
    hits = [_hit(_parent(doc_id=doc, section_id="4", text=quote + " Extra."))]
    result = resolve_section_from_hits(
        document_id=str(doc),
        section_id="4",
        quote=quote,
        hits=hits,
    )
    assert result.ok is True
    assert result.reason == "exact"
    assert result.section_id == "4"


def test_hit_local_unique_quote_match_remaps():
    doc = uuid4()
    quote = (
        "All Company Information shall be protected against unauthorized access, "
        "disclosure, modification, destruction, or loss."
    )
    hits = [
        _hit(_parent(doc_id=doc, section_id="preamble", text=f"Intro. {quote} Outro.")),
        _hit(_parent(doc_id=doc, section_id="other", text="Unrelated policy language here.")),
    ]
    result = resolve_section_from_hits(
        document_id=str(doc),
        section_id="4",
        quote=quote,
        hits=hits,
    )
    assert result.ok is True
    assert result.reason == "unique_quote_match"
    assert result.section_id == "preamble"


def test_hit_local_ambiguous_no_remap():
    doc = uuid4()
    quote = (
        "All Company Information shall be protected against unauthorized access, "
        "disclosure, modification, destruction, or loss."
    )
    hits = [
        _hit(_parent(doc_id=doc, section_id="a", text=quote)),
        _hit(_parent(doc_id=doc, section_id="b", text=quote)),
    ]
    result = resolve_section_from_hits(
        document_id=str(doc),
        section_id="4",
        quote=quote,
        hits=hits,
    )
    assert result.ok is False
    assert result.reason == "ambiguous"


def test_hit_local_short_quote_skips_unique_match():
    doc = uuid4()
    quote = "short quote text"  # < 20
    hits = [
        _hit(_parent(doc_id=doc, section_id="preamble", text=f"xx {quote} yy")),
    ]
    result = resolve_section_from_hits(
        document_id=str(doc),
        section_id="4",
        quote=quote,
        hits=hits,
        min_quote_chars=12,
    )
    # sole_parent still allowed when quote matches
    assert result.ok is True
    assert result.reason == "sole_parent"
    assert result.section_id == "preamble"


def test_hit_local_sole_parent_remaps():
    doc = uuid4()
    # Quote too short for unique_quote_match; sole parent still remaps when it matches.
    quote = "unauthorized access"
    assert len(quote) < 20
    hits = [
        _hit(
            _parent(
                doc_id=doc,
                section_id="preamble",
                text=f"All Company Information shall be protected against {quote}.",
            )
        )
    ]
    result = resolve_section_from_hits(
        document_id=str(doc),
        section_id="4",
        quote=quote,
        hits=hits,
        min_quote_chars=12,
    )
    assert result.ok is True
    assert result.reason == "sole_parent"
    assert result.section_id == "preamble"


def test_resolve_policy_text_no_hits0_fallback():
    doc = uuid4()
    item = ObligationCompareItem(
        obligation_id="o1",
        section_id="8",
        policy_document_id=str(doc),
        policy_section_id="4",
        dimension_label="security",
        status=ComplianceStatus.COMPLIANT,
        severity=Severity.INFO,
        rationale="Aligned with policy controls for access restriction.",
        policy_quote="missing from hit texts entirely here",
    )
    hits = [
        _hit(
            _parent(
                doc_id=doc,
                section_id="preamble",
                text="Different section without the bound id.",
            )
        )
    ]
    assert _resolve_policy_text(item, hits) == ""


def test_compare_hit_local_updates_section_id():
    doc = uuid4()
    quote = (
        "All Company Information shall be protected against unauthorized access, "
        "disclosure, modification, destruction, or loss."
    )
    item = ObligationCompareItem(
        obligation_id="o1",
        section_id="8",
        policy_document_id=str(doc),
        policy_section_id="4",
        dimension_label="security",
        status=ComplianceStatus.COMPLIANT,
        severity=Severity.INFO,
        rationale="Aligned with policy controls for access restriction.",
        policy_quote=quote,
    )
    hits = [_hit(_parent(doc_id=doc, section_id="preamble", text=quote))]
    updated = _maybe_resolve_policy_section_from_hits(
        item,
        hits,
        enabled=True,
        min_quote_chars=12,
    )
    assert updated.policy_section_id == "preamble"
    assert _resolve_policy_text(updated, hits) == quote


@pytest.mark.asyncio
async def test_store_local_sole_parent_and_tenant_cache_key():
    doc = uuid4()
    quote = (
        "All Company Information shall be protected against unauthorized access, "
        "disclosure, modification, destruction, or loss."
    )
    parent = _parent(doc_id=doc, section_id="preamble", text=quote)
    client = MagicMock()
    client.get_section = AsyncMock(return_value=None)
    client.list_sections = AsyncMock(return_value=[parent])
    cache: dict = {}
    result = await resolve_section_from_store(
        client,
        tenant_id="demo",
        document_id=doc,
        section_id="4",
        quote=quote,
        cache=cache,
    )
    assert result.ok is True
    assert result.section_id == "preamble"
    assert ("demo", str(doc)) in cache
    # second call uses cache — list_sections not called again
    client.list_sections.reset_mock()
    result2 = await resolve_section_from_store(
        client,
        tenant_id="demo",
        document_id=doc,
        section_id="4",
        quote=quote,
        cache=cache,
    )
    assert result2.section_id == "preamble"
    client.list_sections.assert_not_called()


@pytest.mark.asyncio
async def test_grounding_empty_section_when_resolve_off():
    client = MagicMock()
    client.get_section = AsyncMock(return_value=None)

    async def _verify_fail(_request):
        return GroundingCheckResult(
            grounded=False,
            quote="candidate quote not in section",
            normalized_quote="candidate quote not in section",
        )

    quote, ok, meta = await verify_quote_with_repair(
        client,
        tenant_id="demo",
        document_id=uuid4(),
        quote="candidate quote not in section xyz long enough text here",
        section_id="s1",
        settings=ReviewSettings(
            quote_repair_enabled=True,
            grounding_section_resolve_ground_enabled=False,
        ),
        stats={},
        verify_fn=_verify_fail,
    )
    assert ok is False
    assert meta.get("grounding_empty_section") is True
    assert meta.get("grounding_section_missing") is True
    assert "grounding_repair_attempted" not in meta


@pytest.mark.asyncio
async def test_grounding_resolve_on_enables_mcp_pass():
    doc = uuid4()
    quote = (
        "All Company Information shall be protected against unauthorized access, "
        "disclosure, modification, destruction, or loss."
    )
    parent = _parent(doc_id=doc, section_id="preamble", text=quote)
    client = MagicMock()

    async def _get_section(request):
        sid = (getattr(request, "section_id", None) or "").strip()
        if sid == "preamble":
            return parent
        return None

    client.get_section = AsyncMock(side_effect=_get_section)
    client.list_sections = AsyncMock(return_value=[parent])

    async def _verify(request):
        sid = (request.section_id or "").strip()
        if sid == "preamble":
            return GroundingCheckResult(
                grounded=True,
                quote=request.quote,
                normalized_quote=request.quote.lower(),
                section_id="preamble",
            )
        return GroundingCheckResult(
            grounded=False,
            quote=request.quote,
            normalized_quote=request.quote.lower(),
            section_id=sid or None,
            message="section not found",
        )

    quote_out, ok, meta = await verify_quote_with_repair(
        client,
        tenant_id="demo",
        document_id=doc,
        quote=quote,
        section_id="4",
        settings=ReviewSettings(
            quote_repair_enabled=False,
            grounding_section_resolve_ground_enabled=True,
        ),
        stats={},
        verify_fn=_verify,
    )
    assert ok is True
    assert quote_out == quote
    assert meta.get("grounding_section_resolved_to") == "preamble"
    assert meta.get("prior_policy_section_id") == "4"


def test_finalize_persists_resolved_policy_section_id():
    doc = uuid4()
    finding = ComplianceFinding(
        finding_id="f1",
        dimension_id="8:sec",
        dimension_label="security_controls",
        status=ComplianceStatus.COMPLIANT,
        severity=Severity.INFO,
        contract_quote="contract quote text here",
        policy_quote="policy quote text here long enough",
        contract_section_id="8",
        policy_section_id="4",
        policy_document_id=doc,
        rationale="Aligned.",
        grounded=False,
    )
    gs = _FindingGroundState(
        finding=finding,
        contract=_QuoteSideState(quote=finding.contract_quote, ok=True),
        policy=_QuoteSideState(
            quote=finding.policy_quote,
            ok=True,
            meta={
                "prior_policy_section_id": "4",
                "grounding_section_resolved_to": "preamble",
                "grounding_section_resolve_reason": "sole_parent",
            },
            resolved_section_id="preamble",
        ),
    )
    out = finalize_grounded_finding(
        gs,
        settings=ReviewSettings(grounding_downgrade_mode="inconclusive"),
        warnings=[],
    )
    assert out is not None
    assert out.grounded is True
    assert out.policy_section_id == "preamble"
