"""Tests for dual-lane ung scoring + policy resolve-on-fail (default OFF)."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from document_core.schemas.chunk import ChunkRole, DocumentKind, IndexedChunk
from document_core.services.quote_match import normalize_for_quote_match, quote_matches
from review_agent.config import ReviewSettings
from review_agent.services.grounding_metrics import is_cite_ungrounded, is_ipc_no_cite
from review_agent.services.section_binding import (
    resolve_section_on_quote_fail,
    unique_policy_doc_from_quote_hits,
)


def _parent(doc_id, section_id: str, text: str) -> IndexedChunk:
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


def test_normalize_strips_replacement_char():
    q = "\ufffd Adhere to equal opportunity"
    h = "Adhere to equal opportunity principles"
    assert "\ufffd" not in normalize_for_quote_match(q)
    assert quote_matches(q, h)


def test_is_cite_ungrounded_excludes_ipc_no_cite():
    ipc = {
        "status": "INSUFFICIENT_POLICY_CONTEXT",
        "grounded": False,
        "contract_quote": "",
        "policy_quote": "",
        "metadata": {"grounding_skip_reason": "ipc_no_quote_claim"},
    }
    assert is_ipc_no_cite(ipc)
    assert not is_cite_ungrounded(ipc)

    cite = {
        "status": "INCONCLUSIVE",
        "grounded": False,
        "contract_quote": "abc",
        "policy_quote": "def",
        "metadata": {"grounding_failed": True, "grounding_failed_side": "policy"},
    }
    assert is_cite_ungrounded(cite)


def test_resync_dual_lane_counts_locked():
    """Lock Present Resync published split: 34 raw = 26 ipc-skip + 8 cite."""
    from pathlib import Path

    root = Path(__file__).resolve().parents[3] / "temp_java_sync" / "outputs"
    folder = root / "phase7_trust_4contract_20260720_resync"
    if not folder.is_dir():
        pytest.skip("resync outputs not present")

    files = [
        "software_support_agreement_vra_smoke.json",
        "vendor_services_agreement_vra_smoke.json",
        "xecurify_nda_pcov_smoke.json",
        "acme_nda_pcov_smoke.json",
    ]
    import json

    raw = cite = 0
    for fname in files:
        data = json.loads((folder / fname).read_text(encoding="utf-8"))
        for f in data.get("findings") or []:
            if f.get("grounded") is False:
                raw += 1
                if is_cite_ungrounded(f):
                    cite += 1
    assert raw == 34
    assert cite == 8
    assert raw - cite == 26


@pytest.mark.asyncio
async def test_resolve_on_quote_fail_unique_match():
    doc_id = uuid4()
    parents = [
        _parent(doc_id, "A", "Wrong section text about fees."),
        _parent(
            doc_id,
            "B",
            "Sensitive Data means any data protected by legal or regulatory requirements.",
        ),
    ]
    client = MagicMock()
    client.list_sections = AsyncMock(return_value=parents)
    quote = "Sensitive Data means any data protected by legal or regulatory requirements."
    result = await resolve_section_on_quote_fail(
        client,
        tenant_id="demo",
        document_id=doc_id,
        section_id="A",
        quote=quote,
        cache={},
        min_quote_chars=12,
    )
    assert result.ok
    assert result.section_id == "B"
    assert result.reason == "unique_quote_match"


@pytest.mark.asyncio
async def test_resolve_on_quote_fail_ambiguous_fail_closed():
    doc_id = uuid4()
    text = "Confidentiality obligations apply to both parties equally under this policy."
    parents = [
        _parent(doc_id, "A", text),
        _parent(doc_id, "B", text),
    ]
    client = MagicMock()
    client.list_sections = AsyncMock(return_value=parents)
    result = await resolve_section_on_quote_fail(
        client,
        tenant_id="demo",
        document_id=doc_id,
        section_id="Z",
        quote=text,
        cache={},
    )
    assert not result.ok
    assert result.reason == "ambiguous"


def test_new_grounding_flags_default_on_after_phase3_gate():
    """Phase 3 (2026-07-20) passed cite≤5 with these ON; kill-switch via env=false."""
    s = ReviewSettings()
    assert s.grounding_policy_section_resolve_on_fail is True
    assert s.grounding_policy_quote_backfill_from_hit is True
    assert s.grounding_policy_document_id_backfill_from_hit is True


def _hit(doc_id, section_id: str, text: str):
    from document_core.schemas.chunk import RetrievalHit

    return RetrievalHit(
        parent_chunk=_parent(doc_id, section_id, text),
        matched_child_ids=[],
        score=0.9,
    )


def test_unique_policy_doc_from_quote_hits_unique():
    doc_a, doc_b = uuid4(), uuid4()
    quote = "Mutual confidentiality obligations covering non-public information."
    hits = [
        _hit(doc_a, "fees", "Wrong section about payment terms and invoices."),
        _hit(doc_b, "conf", f"Intro. {quote} More policy text follows."),
    ]
    bound = unique_policy_doc_from_quote_hits(quote=quote, hits=hits)
    assert bound.ok
    assert bound.document_id == str(doc_b)
    assert bound.section_id == "conf"
    assert bound.reason == "unique_quote_match"


def test_unique_policy_doc_from_quote_hits_ambiguous_fail_closed():
    doc = uuid4()
    quote = "Mutual confidentiality obligations covering non-public information."
    hits = [
        _hit(doc, "a", f"A: {quote}"),
        _hit(doc, "b", f"B: {quote}"),
    ]
    bound = unique_policy_doc_from_quote_hits(quote=quote, hits=hits)
    assert not bound.ok
    assert bound.reason == "ambiguous"


def test_section_backfill_quote_bind_flag_off_noop():
    from document_core.schemas.compliance import ComplianceStatus
    from review_agent.schemas.section_compare import SectionCompareItem
    from review_agent.services.section_compare_llm import _backfill_policy_ids

    doc = uuid4()
    quote = "Vendor agreements shall include mutual confidentiality obligations."
    item = SectionCompareItem(
        section_id="8",
        status=ComplianceStatus.COMPLIANT,
        rationale="Aligned with policy on confidentiality.",
        policy_section_id="pol_confidentiality",
        policy_quote=quote,
    )
    # Multi-hit + playbook section id: legacy path leaves unbound; quote-bind OFF.
    hits = [
        _hit(doc, "fees", "Payment and fees only."),
        _hit(doc, "conf", f"Policy: {quote}"),
    ]
    out = _backfill_policy_ids(
        item,
        hits_by_section={"8": hits},
        quote_bind_enabled=False,
    )
    assert not out.policy_document_id


def test_section_backfill_quote_bind_flag_on_unique():
    from document_core.schemas.compliance import ComplianceStatus
    from review_agent.schemas.section_compare import SectionCompareItem
    from review_agent.services.section_compare_llm import _backfill_policy_ids

    doc = uuid4()
    quote = "Vendor agreements shall include mutual confidentiality obligations."
    item = SectionCompareItem(
        section_id="8",
        status=ComplianceStatus.COMPLIANT,
        rationale="Aligned with policy on confidentiality.",
        policy_section_id="pol_confidentiality",
        policy_quote=quote,
    )
    out = _backfill_policy_ids(
        item,
        hits_by_section={
            "8": [
                _hit(doc, "fees", "Payment and fees only."),
                _hit(doc, "conf", f"Policy: {quote}"),
            ]
        },
        quote_bind_enabled=True,
    )
    assert out.policy_document_id == str(doc)
    assert out.policy_section_id == "conf"
