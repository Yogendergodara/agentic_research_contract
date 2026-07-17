"""Tests for grounding downgrade + post-grounding coverage (P4.4)."""

from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from document_core.schemas.chunk import (
    ChunkRole,
    DocumentKind,
    GroundingCheckResult,
    IngestResult,
    IndexedChunk,
    StructureConfidence,
)
from document_core.schemas.compliance import ComplianceFinding, ComplianceStatus, Severity
from review_agent.config import ReviewSettings
from review_agent.graph.nodes import grounding_node
from review_agent.services.grounding_quote import verify_quote_with_repair


def _ingest_result() -> IngestResult:
    return IngestResult(
        document_id=uuid4(),
        tenant_id="demo",
        kind=DocumentKind.CONTRACT,
        title="MSA",
        parent_count=1,
        child_count=0,
        structure_confidence=StructureConfidence.HIGH,
    )


def _finding(**overrides) -> ComplianceFinding:
    base = ComplianceFinding(
        finding_id="f1",
        dimension_id="s1:liability",
        dimension_label="Liability Cap",
        status=ComplianceStatus.NON_COMPLIANT,
        severity=Severity.CRITICAL,
        contract_quote="bad quote not in doc",
        policy_quote="policy quote",
        contract_section_id="s1",
        policy_document_id=uuid4(),
        rationale="Cap too low.",
        metadata={"source": "playbook_compare"},
    )
    return base.model_copy(update=overrides)


@pytest.mark.asyncio
async def test_grounding_downgrades_instead_of_drop(monkeypatch):
    monkeypatch.setattr(
        "review_agent.graph.nodes.get_settings",
        lambda: ReviewSettings(
            grounding_downgrade_not_drop=True,
            grounding_downgrade_mode="inconclusive",
            grounding_rerun_coverage=False,
            quote_repair_enabled=False,
            guard_pass_enabled=False,
        ),
    )
    client = MagicMock()
    client.verify_quote = AsyncMock(
        return_value=GroundingCheckResult(
            grounded=False,
            quote="bad quote not in doc",
            normalized_quote="bad quote not in doc",
        )
    )
    client.verify_policy_quote = AsyncMock(
        return_value=GroundingCheckResult(
            grounded=True,
            quote="policy quote",
            normalized_quote="policy quote",
        )
    )
    client.get_section = AsyncMock(return_value=None)

    state = {
        "tenant_id": "demo",
        "ingest_result": _ingest_result(),
        "findings": [_finding()],
        "indexed_policies": [],
    }
    result = await grounding_node(state, client)
    grounded = result["grounded_findings"]
    assert len(grounded) == 1
    assert grounded[0].status == ComplianceStatus.INCONCLUSIVE
    assert grounded[0].metadata.get("grounding_failed") is True
    assert grounded[0].metadata.get("prior_status") == ComplianceStatus.NON_COMPLIANT.value
    # G2a-R2: failed quotes are kept (not blanked) for dump honesty
    assert grounded[0].contract_quote == "bad quote not in doc"
    assert grounded[0].metadata.get("prior_contract_quote") == "bad quote not in doc"
    assert grounded[0].metadata.get("grounding_failed_side") == "contract"

@pytest.mark.asyncio
async def test_grounding_default_downgrades_ungrounded(monkeypatch):
    monkeypatch.setattr(
        "review_agent.graph.nodes.get_settings",
        lambda: ReviewSettings(
            grounding_rerun_coverage=False,
            quote_repair_enabled=False,
            guard_pass_enabled=False,
            grounding_downgrade_mode="inconclusive",
            verdict_trust_gates_enabled=False,
        ),
    )
    client = MagicMock()
    client.verify_quote = AsyncMock(
        return_value=GroundingCheckResult(
            grounded=False,
            quote="bad quote not in doc",
            normalized_quote="bad quote not in doc",
        )
    )
    client.verify_policy_quote = AsyncMock(
        return_value=GroundingCheckResult(
            grounded=True,
            quote="policy quote",
            normalized_quote="policy quote",
        )
    )
    client.get_section = AsyncMock(return_value=None)

    state = {
        "tenant_id": "demo",
        "ingest_result": _ingest_result(),
        "findings": [_finding()],
        "indexed_policies": [],
    }
    result = await grounding_node(state, client)
    grounded = result["grounded_findings"]
    assert len(grounded) == 1
    assert grounded[0].status == ComplianceStatus.INCONCLUSIVE
    assert grounded[0].metadata.get("grounding_failed") is True


@pytest.mark.asyncio
async def test_grounding_keep_status_flag_explicit(monkeypatch):
    monkeypatch.setattr(
        "review_agent.graph.nodes.get_settings",
        lambda: ReviewSettings(
            grounding_rerun_coverage=False,
            quote_repair_enabled=False,
            guard_pass_enabled=False,
            grounding_downgrade_mode="keep_status_flag",
            verdict_trust_gates_enabled=False,
        ),
    )
    client = MagicMock()
    client.verify_quote = AsyncMock(
        return_value=GroundingCheckResult(
            grounded=False,
            quote="bad quote not in doc",
            normalized_quote="bad quote not in doc",
        )
    )
    client.verify_policy_quote = AsyncMock(
        return_value=GroundingCheckResult(
            grounded=True,
            quote="policy quote",
            normalized_quote="policy quote",
        )
    )
    client.get_section = AsyncMock(return_value=None)

    state = {
        "tenant_id": "demo",
        "ingest_result": _ingest_result(),
        "findings": [_finding()],
        "indexed_policies": [],
    }
    result = await grounding_node(state, client)
    grounded = result["grounded_findings"]
    assert len(grounded) == 1
    assert grounded[0].status == ComplianceStatus.NON_COMPLIANT
    assert grounded[0].metadata.get("grounding_failed") is True
    assert grounded[0].grounded is False
    assert grounded[0].contract_quote == "bad quote not in doc"
    assert grounded[0].metadata.get("prior_contract_quote") == "bad quote not in doc"
    assert grounded[0].metadata.get("grounding_failed_side") == "contract"

@pytest.mark.asyncio
async def test_grounding_rerun_coverage_backfill(monkeypatch):
    monkeypatch.setattr(
        "review_agent.graph.nodes.get_settings",
        lambda: ReviewSettings(
            grounding_downgrade_not_drop=True,
            grounding_rerun_coverage=True,
            enforce_section_coverage=True,
            review_min_section_chars=10,
            guard_pass_enabled=False,
        ),
    )
    client = MagicMock()
    client.verify_quote = AsyncMock(
        return_value=GroundingCheckResult(
            grounded=True,
            quote="ok",
            normalized_quote="ok",
        )
    )
    client.verify_policy_quote = AsyncMock(
        return_value=GroundingCheckResult(
            grounded=True,
            quote="ok",
            normalized_quote="ok",
        )
    )

    section = IndexedChunk(
        chunk_id="c1",
        document_id=uuid4(),
        tenant_id="demo",
        kind=DocumentKind.CONTRACT,
        chunk_role=ChunkRole.PARENT,
        section_id="s2",
        section_path="s2",
        title="Uncovered",
        text="This section has enough text to be reviewable.",
    )
    state = {
        "tenant_id": "demo",
        "ingest_result": _ingest_result(),
        "findings": [],
        "indexed_policies": [],
        "section_review_sections": [section.model_dump(mode="json")],
    }
    result = await grounding_node(state, client)
    coverage = result.get("section_coverage") or {}
    assert coverage.get("post_grounding_backfill_count", 0) >= 1
    assert any(
        f.contract_section_id == "s2"
        for f in result["grounded_findings"]
    )


@pytest.mark.asyncio
async def test_grounding_keep_status_flag_attempts_quote_repair(monkeypatch):
    from review_agent.schemas.quote_repair import QuoteRepairResult

    monkeypatch.setattr(
        "review_agent.graph.nodes.get_settings",
        lambda: ReviewSettings(
            grounding_rerun_coverage=False,
            quote_repair_enabled=True,
            quote_repair_batch_enabled=False,
            grounding_quote_repair_before_keep_flag=True,
            grounding_skip_compare_validated_quotes=True,
            guard_pass_enabled=False,
            grounding_downgrade_mode="keep_status_flag",
            verdict_trust_gates_enabled=False,
        ),
    )
    client = MagicMock()
    client.verify_quote = AsyncMock(
        return_value=GroundingCheckResult(
            grounded=False,
            quote="bad quote not in doc",
            normalized_quote="bad quote not in doc",
        )
    )
    client.verify_policy_quote = AsyncMock(
        return_value=GroundingCheckResult(
            grounded=True,
            quote="policy quote",
            normalized_quote="policy quote",
        )
    )
    client.get_section = AsyncMock(
        return_value=IndexedChunk(
            chunk_id="c1",
            document_id=uuid4(),
            tenant_id="demo",
            kind=DocumentKind.CONTRACT,
            chunk_role=ChunkRole.PARENT,
            section_id="s1",
            section_path="s1",
            title="Liability",
            text="The actual contract quote text appears here verbatim.",
        )
    )

    async def _fake_repair(**_kwargs):
        return QuoteRepairResult(
            repaired_quote="The actual contract quote text appears here verbatim.",
            repair_notes="picked substring",
        )

    monkeypatch.setattr(
        "review_agent.services.quote_repair_llm.repair_quote_for_section",
        _fake_repair,
    )

    recheck_calls = 0

    async def _verify_then_ground(*args, **kwargs):
        nonlocal recheck_calls
        recheck_calls += 1
        if recheck_calls == 1:
            return GroundingCheckResult(
                grounded=False,
                quote="bad quote not in doc",
                normalized_quote="bad quote not in doc",
            )
        return GroundingCheckResult(
            grounded=True,
            quote="The actual contract quote text appears here verbatim.",
            normalized_quote="the actual contract quote text appears here verbatim.",
            section_id="s1",
        )

    client.verify_quote = AsyncMock(side_effect=_verify_then_ground)

    state = {
        "tenant_id": "demo",
        "ingest_result": _ingest_result(),
        "findings": [
            _finding(
                metadata={
                    "source": "playbook_compare",
                    "quote_validated_at_compare": True,
                }
            )
        ],
        "indexed_policies": [],
    }
    result = await grounding_node(state, client)
    grounded = result["grounded_findings"]
    assert len(grounded) == 1
    assert grounded[0].status == ComplianceStatus.NON_COMPLIANT
    assert grounded[0].grounded is True
    assert grounded[0].metadata.get("quote_repair_used") is True


@pytest.mark.asyncio
async def test_grounding_quote_rejects_section_mismatch():
    async def _verify_mismatch(_request):
        return GroundingCheckResult(
            grounded=True,
            quote="Managed security services",
            normalized_quote="managed security services",
            section_id="8",
        )

    client = MagicMock()
    client.get_section = AsyncMock(return_value=None)

    quote, ok, meta = await verify_quote_with_repair(
        client,
        tenant_id="demo",
        document_id=uuid4(),
        quote="Managed security services",
        section_id="3",
        settings=ReviewSettings(quote_repair_enabled=False),
        stats={},
        verify_fn=_verify_mismatch,
    )
    assert quote == "Managed security services"
    assert ok is False
    assert meta.get("grounding_section_mismatch") is True
    assert meta.get("grounding_matched_section_id") == "8"


@pytest.mark.asyncio
async def test_pre_repair_anchor_grounds_near_miss():
    """Wave 5 PR-G1: near-paraphrase fails MCP; anchor finds verbatim span → pass without LLM."""
    section_text = (
        "The Vendor shall not subcontract any material portion of the Services "
        "without obtaining the Company prior written consent."
    )
    # Not an exact substring (drops "any" / "prior") but high token overlap for anchor.
    paraphrase = (
        "The Vendor shall not subcontract material portion of the Services "
        "without obtaining the Company written consent."
    )
    calls = 0

    async def _verify(_request):
        nonlocal calls
        calls += 1
        quote = getattr(_request, "quote", "") or ""
        if quote == paraphrase:
            return GroundingCheckResult(
                grounded=False,
                quote=quote,
                normalized_quote=quote.lower(),
            )
        return GroundingCheckResult(
            grounded=True,
            quote=quote,
            normalized_quote=quote.lower(),
            section_id="13",
        )

    client = MagicMock()
    client.get_section = AsyncMock(
        return_value=IndexedChunk(
            chunk_id="c13",
            document_id=uuid4(),
            tenant_id="demo",
            kind=DocumentKind.CONTRACT,
            chunk_role=ChunkRole.PARENT,
            section_id="13",
            section_path="13",
            title="Subcontracting",
            text=section_text,
        )
    )

    quote, ok, meta = await verify_quote_with_repair(
        client,
        tenant_id="demo",
        document_id=uuid4(),
        quote=paraphrase,
        section_id="13",
        settings=ReviewSettings(quote_repair_enabled=False),
        stats={},
        verify_fn=_verify,
    )
    assert ok is True
    assert meta.get("grounding_anchor_used") is True
    assert quote in section_text
    assert calls >= 2


@pytest.mark.asyncio
async def test_post_repair_anchor_when_repair_near_miss(monkeypatch):
    """Wave 5 PR-G1: LLM repair returns near-miss; post-anchor + MCP pass."""
    from review_agent.schemas.quote_repair import QuoteRepairResult

    section_text = (
        "This Agreement may be amended only in a written instrument signed by both Parties."
    )
    bad = "xyzzy totally unrelated invented text not present anywhere here"
    soft_repair = (
        "Agreement may be amended only in a written instrument signed by both Parties"
    )

    async def _verify(_request):
        quote = getattr(_request, "quote", "") or ""
        if quote == section_text or (quote and quote in section_text):
            return GroundingCheckResult(
                grounded=True,
                quote=quote,
                normalized_quote=quote.lower(),
                section_id="10",
            )
        return GroundingCheckResult(
            grounded=False,
            quote=quote,
            normalized_quote=quote.lower(),
        )

    async def _fake_repair(**_kwargs):
        return QuoteRepairResult(
            repaired_quote=soft_repair,
            repair_notes="near span",
        )

    client = MagicMock()
    client.get_section = AsyncMock(
        return_value=IndexedChunk(
            chunk_id="c10",
            document_id=uuid4(),
            tenant_id="demo",
            kind=DocumentKind.CONTRACT,
            chunk_role=ChunkRole.PARENT,
            section_id="10",
            section_path="10",
            title="Amendments",
            text=section_text,
        )
    )
    monkeypatch.setattr(
        "review_agent.services.quote_repair_llm.repair_quote_for_section",
        _fake_repair,
    )

    quote, ok, meta = await verify_quote_with_repair(
        client,
        tenant_id="demo",
        document_id=uuid4(),
        quote=bad,
        section_id="10",
        settings=ReviewSettings(quote_repair_enabled=True),
        stats={},
        verify_fn=_verify,
    )
    assert ok is True
    assert quote in section_text
    assert meta.get("grounding_anchor_used") is True or meta.get("quote_repair_used") is True


@pytest.mark.asyncio
async def test_keep_status_flag_unchanged_when_anchor_and_repair_fail(monkeypatch):
    monkeypatch.setattr(
        "review_agent.graph.nodes.get_settings",
        lambda: ReviewSettings(
            grounding_rerun_coverage=False,
            quote_repair_enabled=True,
            quote_repair_batch_enabled=False,
            grounding_quote_repair_before_keep_flag=True,
            guard_pass_enabled=False,
            grounding_downgrade_mode="keep_status_flag",
            verdict_trust_gates_enabled=False,
        ),
    )
    client = MagicMock()
    client.verify_quote = AsyncMock(
        return_value=GroundingCheckResult(
            grounded=False,
            quote="totally invented clause never in document",
            normalized_quote="totally invented clause never in document",
        )
    )
    client.verify_policy_quote = AsyncMock(
        return_value=GroundingCheckResult(
            grounded=True,
            quote="policy quote",
            normalized_quote="policy quote",
        )
    )
    client.get_section = AsyncMock(
        return_value=IndexedChunk(
            chunk_id="c1",
            document_id=uuid4(),
            tenant_id="demo",
            kind=DocumentKind.CONTRACT,
            chunk_role=ChunkRole.PARENT,
            section_id="s1",
            section_path="s1",
            title="Liability",
            text="Cap of liability is limited to fees paid in the prior twelve months.",
        )
    )

    async def _fake_repair(**_kwargs):
        from review_agent.schemas.quote_repair import QuoteRepairResult

        return QuoteRepairResult(repaired_quote="", repair_notes="no match")

    monkeypatch.setattr(
        "review_agent.services.quote_repair_llm.repair_quote_for_section",
        _fake_repair,
    )

    state = {
        "tenant_id": "demo",
        "ingest_result": _ingest_result(),
        "findings": [_finding()],
        "indexed_policies": [],
    }
    result = await grounding_node(state, client)
    grounded = result["grounded_findings"]
    assert len(grounded) == 1
    assert grounded[0].grounded is False
    assert grounded[0].status == ComplianceStatus.NON_COMPLIANT
    assert grounded[0].metadata.get("grounding_failed") is True
    # G2a-R2: original failed candidate kept (not blanked)
    assert grounded[0].contract_quote == "bad quote not in doc"
    assert grounded[0].metadata.get("prior_contract_quote") == "bad quote not in doc"
    assert grounded[0].metadata.get("grounding_failed_side") == "contract"

@pytest.mark.asyncio
async def test_grounding_quote_repairs_section_mismatch(monkeypatch):
    from review_agent.schemas.quote_repair import QuoteRepairResult

    calls = 0

    async def _verify_then_match(_request):
        nonlocal calls
        calls += 1
        quote = getattr(_request, "quote", "") or ""
        # Paraphrase-like short span matches section text as substring — force MCP
        # section mismatch on early calls so repair (not pre-anchor alone) is required.
        if quote == "Managed security services":
            return GroundingCheckResult(
                grounded=True,
                quote=quote,
                normalized_quote="managed security services",
                section_id="8",
            )
        return GroundingCheckResult(
            grounded=True,
            quote=quote,
            normalized_quote=quote.lower(),
            section_id="3",
        )

    async def _fake_repair(**_kwargs):
        return QuoteRepairResult(
            repaired_quote="Managed security services described in this section.",
            repair_notes="selected a section-specific substring",
        )

    client = MagicMock()
    client.get_section = AsyncMock(
        return_value=IndexedChunk(
            chunk_id="c3",
            document_id=uuid4(),
            tenant_id="demo",
            kind=DocumentKind.CONTRACT,
            chunk_role=ChunkRole.PARENT,
            section_id="3",
            section_path="3",
            title="Services",
            text="Managed security services described in this section.",
        )
    )
    monkeypatch.setattr(
        "review_agent.services.quote_repair_llm.repair_quote_for_section",
        _fake_repair,
    )

    quote, ok, meta = await verify_quote_with_repair(
        client,
        tenant_id="demo",
        document_id=uuid4(),
        quote="Managed security services",
        section_id="3",
        settings=ReviewSettings(quote_repair_enabled=True),
        stats={},
        verify_fn=_verify_then_match,
    )
    assert ok is True
    assert quote == "Managed security services described in this section."
    assert meta.get("quote_repair_used") is True


@pytest.mark.asyncio
async def test_grounding_keeps_compliant_with_empty_policy_quote(monkeypatch):
    monkeypatch.setattr(
        "review_agent.graph.nodes.get_settings",
        lambda: ReviewSettings(
            grounding_downgrade_not_drop=True,
            grounding_rerun_coverage=False,
            grounding_relax_compliant_empty_policy=True,
            quote_repair_enabled=False,
            guard_pass_enabled=False,
            verdict_trust_gates_enabled=False,
        ),
    )
    client = MagicMock()
    client.verify_quote = AsyncMock(
        return_value=GroundingCheckResult(
            grounded=True,
            quote="Support and respect internationally proclaimed human rights",
            normalized_quote="support and respect internationally proclaimed human rights",
        )
    )
    client.verify_policy_quote = AsyncMock()

    state = {
        "tenant_id": "demo",
        "ingest_result": _ingest_result(),
        "findings": [
            _finding(
                status=ComplianceStatus.COMPLIANT,
                severity=Severity.INFO,
                contract_quote="Support and respect internationally proclaimed human rights",
                policy_quote="",
                rationale="Contract aligns with the policy human rights requirement.",
            )
        ],
        "indexed_policies": [],
    }
    result = await grounding_node(state, client)
    grounded = result["grounded_findings"]
    assert len(grounded) == 1
    assert grounded[0].status == ComplianceStatus.COMPLIANT
    assert grounded[0].grounded is True


@pytest.mark.asyncio
async def test_grounding_empty_section_not_repair_attempted():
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
        quote="candidate quote not in section",
        section_id="s1",
        settings=ReviewSettings(quote_repair_enabled=True),
        stats={},
        verify_fn=_verify_fail,
    )
    assert ok is False
    assert meta.get("grounding_empty_section") is True
    assert "grounding_repair_attempted" not in meta


@pytest.mark.asyncio
async def test_grounding_orphan_policy_quote_fails(monkeypatch):
    monkeypatch.setattr(
        "review_agent.graph.nodes.get_settings",
        lambda: ReviewSettings(
            grounding_rerun_coverage=False,
            quote_repair_enabled=False,
            guard_pass_enabled=False,
            grounding_downgrade_mode="keep_status_flag",
            verdict_trust_gates_enabled=False,
        ),
    )
    client = MagicMock()
    client.verify_quote = AsyncMock(
        return_value=GroundingCheckResult(
            grounded=True,
            quote="contract quote text",
            normalized_quote="contract quote text",
        )
    )
    client.verify_policy_quote = AsyncMock()

    state = {
        "tenant_id": "demo",
        "ingest_result": _ingest_result(),
        "findings": [
            _finding(
                policy_quote="orphan policy quote without document id",
                policy_document_id=None,
            )
        ],
        "indexed_policies": [],
    }
    result = await grounding_node(state, client)
    grounded = result["grounded_findings"]
    assert len(grounded) == 1
    assert grounded[0].grounded is False
    assert grounded[0].policy_quote == "orphan policy quote without document id"
    assert grounded[0].metadata.get("grounding_orphan_policy_quote") is True
    assert grounded[0].metadata.get("grounding_failed_side") == "policy"
    client.verify_policy_quote.assert_not_called()


@pytest.mark.asyncio
async def test_g2c_populated_policy_quote_mcp_fail_stays_ungrounded(monkeypatch):
    """G2c: populated quote must MCP-verify; fail → grounded false (honest)."""
    monkeypatch.setattr(
        "review_agent.graph.nodes.get_settings",
        lambda: ReviewSettings(
            grounding_downgrade_not_drop=True,
            grounding_downgrade_mode="keep_status_flag",
            grounding_rerun_coverage=False,
            quote_repair_enabled=False,
            grounding_skip_compare_validated_quotes=True,
            guard_pass_enabled=False,
            verdict_trust_gates_enabled=False,
        ),
    )
    policy_doc = uuid4()
    populated = (
        "Vendor shall notify Customer of any security incident "
        "within forty-eight (48) hours of discovery."
    )
    client = MagicMock()
    client.verify_quote = AsyncMock(
        return_value=GroundingCheckResult(
            grounded=True,
            quote="Supplier shall notify of security incidents promptly.",
            normalized_quote="supplier shall notify of security incidents promptly.",
            section_id="s1",
        )
    )
    client.verify_policy_quote = AsyncMock(
        return_value=GroundingCheckResult(
            grounded=False,
            quote=populated,
            normalized_quote=populated.lower(),
        )
    )
    client.get_section = AsyncMock(return_value=None)

    state = {
        "tenant_id": "demo",
        "ingest_result": _ingest_result(),
        "findings": [
            _finding(
                status=ComplianceStatus.COMPLIANT,
                severity=Severity.INFO,
                contract_quote="Supplier shall notify of security incidents promptly.",
                policy_quote=populated,
                policy_document_id=policy_doc,
                policy_section_id="preamble",
                rationale="Contract aligns with security incident notification.",
                metadata={
                    "source": "obligation_compare",
                    "policy_quote_populated": True,
                    "quote_validated_at_compare": True,
                },
            )
        ],
        "indexed_policies": [],
    }
    result = await grounding_node(state, client)
    grounded = result["grounded_findings"]
    assert len(grounded) == 1
    assert grounded[0].grounded is False
    assert grounded[0].metadata.get("policy_populate_mcp_fail") is True
    client.verify_policy_quote.assert_called()


@pytest.mark.asyncio
async def test_b3c_compare_validated_still_repairs_after_mcp_fail(monkeypatch):
    """B3c: quote_validated_at_compare must not skip repair when MCP fails."""
    from review_agent.schemas.quote_repair import QuoteRepairResult

    monkeypatch.setattr(
        "review_agent.graph.nodes.get_settings",
        lambda: ReviewSettings(
            grounding_rerun_coverage=False,
            quote_repair_enabled=True,
            quote_repair_batch_enabled=False,
            grounding_quote_repair_before_keep_flag=False,
            grounding_skip_compare_validated_quotes=True,
            guard_pass_enabled=False,
            grounding_downgrade_mode="keep_status_flag",
            verdict_trust_gates_enabled=False,
        ),
    )
    section_text = "The actual contract quote text appears here verbatim."
    client = MagicMock()
    client.verify_policy_quote = AsyncMock(
        return_value=GroundingCheckResult(
            grounded=True,
            quote="policy quote",
            normalized_quote="policy quote",
            section_id="p1",
        )
    )
    client.get_section = AsyncMock(
        return_value=IndexedChunk(
            chunk_id="c1",
            document_id=uuid4(),
            tenant_id="demo",
            kind=DocumentKind.CONTRACT,
            chunk_role=ChunkRole.PARENT,
            section_id="s1",
            section_path="s1",
            title="Liability",
            text=section_text,
        )
    )

    async def _fake_repair(**_kwargs):
        return QuoteRepairResult(
            repaired_quote=section_text,
            repair_notes="picked substring",
        )

    monkeypatch.setattr(
        "review_agent.services.quote_repair_llm.repair_quote_for_section",
        _fake_repair,
    )

    async def _verify_contract(request):
        q = (request.quote or "").strip()
        if q == section_text:
            return GroundingCheckResult(
                grounded=True,
                quote=section_text,
                normalized_quote=section_text.lower(),
                section_id="s1",
            )
        return GroundingCheckResult(
            grounded=False,
            quote=q,
            normalized_quote=q.lower(),
        )

    client.verify_quote = AsyncMock(side_effect=_verify_contract)

    state = {
        "tenant_id": "demo",
        "ingest_result": _ingest_result(),
        "findings": [
            _finding(
                contract_quote="bad paraphrased liability quote",
                policy_quote="policy quote",
                metadata={
                    "source": "obligation_compare",
                    "quote_validated_at_compare": True,
                },
            )
        ],
        "indexed_policies": [],
    }
    result = await grounding_node(state, client)
    grounded = result["grounded_findings"]
    assert len(grounded) == 1
    assert grounded[0].grounded is True
    assert grounded[0].contract_quote == section_text
    assert grounded[0].metadata.get("quote_repair_used") is True
    assert int(grounded[0].metadata.get("b3_repair_count") or 0) == 1
    assert int(grounded[0].metadata.get("b3_anchor_count") or 0) <= 2


@pytest.mark.asyncio
async def test_b3_caps_anchor_le_2_repair_le_1(monkeypatch):
    """Caps: b3_anchor_count ≤ 2 and b3_repair_count ≤ 1 per side."""
    from review_agent.schemas.quote_repair import QuoteRepairResult
    from review_agent.services.grounding_quote import ground_findings_quotes

    settings = ReviewSettings(
        quote_repair_enabled=True,
        quote_repair_batch_enabled=False,
        grounding_skip_compare_validated_quotes=True,
        grounding_quote_repair_before_keep_flag=False,
        grounding_downgrade_mode="keep_status_flag",
        verdict_trust_gates_enabled=False,
    )
    section_text = (
        "Notice shall become effective upon confirmed delivery of the written notice."
    )
    client = MagicMock()
    client.verify_quote = AsyncMock(
        return_value=GroundingCheckResult(
            grounded=False,
            quote="x",
            normalized_quote="x",
        )
    )
    client.verify_policy_quote = AsyncMock(
        return_value=GroundingCheckResult(
            grounded=True,
            quote="policy quote",
            normalized_quote="policy quote",
        )
    )
    client.get_section = AsyncMock(
        return_value=IndexedChunk(
            chunk_id="c1",
            document_id=uuid4(),
            tenant_id="demo",
            kind=DocumentKind.CONTRACT,
            chunk_role=ChunkRole.PARENT,
            section_id="s1",
            section_path="s1",
            title="Notice",
            text=section_text,
        )
    )

    async def _fake_repair(**_kwargs):
        return QuoteRepairResult(
            repaired_quote="still not a real substring of the section text at all",
            repair_notes="failed",
        )

    monkeypatch.setattr(
        "review_agent.services.quote_repair_llm.repair_quote_for_section",
        _fake_repair,
    )

    finding = _finding(
        contract_quote="totally invented notice wording that is not in section",
        policy_quote="policy quote",
        metadata={"quote_validated_at_compare": True},
    )
    states, _stats = await ground_findings_quotes(
        client,
        tenant_id="demo",
        contract_document_id=uuid4(),
        findings=[finding],
        settings=settings,
    )
    assert len(states) == 1
    side = states[0].contract
    assert side is not None
    assert side.ok is False
    assert int(side.meta.get("b3_anchor_count") or 0) <= 2
    assert int(side.meta.get("b3_repair_count") or 0) <= 1


@pytest.mark.asyncio
async def test_b3e_true_missing_quote_stays_ungrounded_keeps_quote(monkeypatch):
    """B3e honesty: quote not in doc → grounded false; quote kept (G2a)."""
    from review_agent.schemas.quote_repair import QuoteRepairResult

    monkeypatch.setattr(
        "review_agent.graph.nodes.get_settings",
        lambda: ReviewSettings(
            grounding_rerun_coverage=False,
            quote_repair_enabled=True,
            quote_repair_batch_enabled=False,
            grounding_skip_compare_validated_quotes=True,
            grounding_quote_repair_before_keep_flag=False,
            guard_pass_enabled=False,
            grounding_downgrade_mode="keep_status_flag",
            verdict_trust_gates_enabled=False,
        ),
    )
    bad = "This claim does not appear anywhere in the contract section text."
    client = MagicMock()
    client.verify_quote = AsyncMock(
        return_value=GroundingCheckResult(
            grounded=False,
            quote=bad,
            normalized_quote=bad.lower(),
        )
    )
    client.verify_policy_quote = AsyncMock(
        return_value=GroundingCheckResult(
            grounded=True,
            quote="policy quote",
            normalized_quote="policy quote",
        )
    )
    client.get_section = AsyncMock(
        return_value=IndexedChunk(
            chunk_id="c1",
            document_id=uuid4(),
            tenant_id="demo",
            kind=DocumentKind.CONTRACT,
            chunk_role=ChunkRole.PARENT,
            section_id="s1",
            section_path="s1",
            title="Misc",
            text="Unrelated confidentiality obligations for non-public information.",
        )
    )

    async def _fake_repair(**_kwargs):
        return QuoteRepairResult(repaired_quote="", repair_notes="no span")

    monkeypatch.setattr(
        "review_agent.services.quote_repair_llm.repair_quote_for_section",
        _fake_repair,
    )

    state = {
        "tenant_id": "demo",
        "ingest_result": _ingest_result(),
        "findings": [
            _finding(
                contract_quote=bad,
                policy_quote="policy quote",
                metadata={"quote_validated_at_compare": True},
            )
        ],
        "indexed_policies": [],
    }
    result = await grounding_node(state, client)
    grounded = result["grounded_findings"]
    assert len(grounded) == 1
    assert grounded[0].grounded is False
    assert grounded[0].contract_quote == bad
    assert grounded[0].metadata.get("grounding_failed") is True
