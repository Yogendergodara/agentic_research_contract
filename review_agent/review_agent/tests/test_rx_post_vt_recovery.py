"""Phase RX — post-VT recovery tests."""

from __future__ import annotations

from uuid import uuid4

import pytest
from document_core.schemas.chunk import ChunkRole, DocumentKind, IndexedChunk
from document_core.schemas.compliance import ComplianceFinding, ComplianceStatus, Severity
from review_agent.config import ReviewSettings
from review_agent.graph.section_compare_nodes import _sections_for_legacy_compare
from review_agent.services.finding_dedupe import arbitrate_findings
from review_agent.services.guard_pass import _should_guard


def _section(section_id: str) -> IndexedChunk:
    return IndexedChunk(
        chunk_id=f"c-{section_id}",
        document_id=uuid4(),
        tenant_id="demo",
        kind=DocumentKind.CONTRACT,
        chunk_role=ChunkRole.PARENT,
        section_id=section_id,
        section_path=section_id,
        title=f"Section {section_id}",
        text=f"Body for {section_id}." * 5,
    )


def _routing_settings(**overrides) -> ReviewSettings:
    base = {
        "obligation_routing_enabled": True,
        "obligation_compare_enabled": True,
        "obligation_section_cutover_mode": "ipc_fallback",
    }
    base.update(overrides)
    return ReviewSettings(**base)


def test_sections_compare_all_when_obligation_compare_failed():
    sections = [_section("1"), _section("2")]
    state = {
        "tenant_id": "tenant-a",
        "obligations": [
            {"obligation_id": "1-o0", "section_id": "1", "text": "Obligation one"},
            {"obligation_id": "2-o0", "section_id": "2", "text": "Obligation two"},
        ],
        "compliance_stats": {"obligation_compare_failed": True},
    }
    settings = _routing_settings()
    selected, forced = _sections_for_legacy_compare(sections, state, settings)
    assert len(selected) == 2
    assert {s.section_id for s in selected} == {"1", "2"}
    assert forced == 0


def test_sections_cutover_skip_when_obligation_compare_ok():
    sections = [_section("1"), _section("2")]
    state = {
        "tenant_id": "tenant-a",
        "obligations": [
            {"obligation_id": "1-o0", "section_id": "1", "text": "Obligation one"},
            {"obligation_id": "2-o0", "section_id": "2", "text": "Obligation two"},
        ],
        "compliance_stats": {},
    }
    settings = _routing_settings(obligation_section_cutover_mode="skip")
    selected, forced = _sections_for_legacy_compare(sections, state, settings)
    assert selected == []
    assert forced == 0


def test_arbitrate_preserves_coverage_backfill():
    backfill = ComplianceFinding(
        finding_id="bf-1",
        dimension_id="5:coverage_backfill",
        dimension_label="Section 5 — review incomplete",
        status=ComplianceStatus.INCONCLUSIVE,
        severity=Severity.INFO,
        contract_section_id="5",
        rationale="No finding was produced for this section.",
        metadata={"gap_type": "coverage_backfill", "review_outcome": "pipeline_incomplete"},
    )
    compare = ComplianceFinding(
        finding_id="cmp-1",
        dimension_id="5:payment",
        dimension_label="Payment Terms",
        status=ComplianceStatus.INCONCLUSIVE,
        severity=Severity.INFO,
        contract_section_id="5",
        contract_quote="Net 30 payment.",
        rationale="Policy quote missing.",
    )
    kept, removed = arbitrate_findings([backfill, compare])
    assert removed == 0
    assert len(kept) == 2


def test_guard_checks_grounded_compliant_when_enabled():
    finding = ComplianceFinding(
        finding_id="c-1",
        dimension_id="3:conf",
        dimension_label="Confidentiality",
        status=ComplianceStatus.COMPLIANT,
        severity=Severity.INFO,
        contract_section_id="3",
        contract_quote="Each party shall keep information confidential.",
        policy_quote="Confidential information must be protected per policy section 4.",
        rationale="Contract language aligns with policy confidentiality requirements.",
        grounded=True,
    )
    settings = ReviewSettings(
        guard_pass_enabled=True,
        guard_pass_non_compliant_only=True,
        guard_pass_grounded_compliant_enabled=True,
    )
    assert _should_guard(finding, settings) is True


def test_guard_skips_compliant_when_grounded_guard_disabled():
    finding = ComplianceFinding(
        finding_id="c-2",
        dimension_id="3:conf",
        dimension_label="Confidentiality",
        status=ComplianceStatus.COMPLIANT,
        severity=Severity.INFO,
        contract_section_id="3",
        contract_quote="Each party shall keep information confidential.",
        policy_quote="Confidential information must be protected.",
        rationale="Aligned.",
        grounded=True,
    )
    settings = ReviewSettings(
        guard_pass_non_compliant_only=True,
        guard_pass_grounded_compliant_enabled=False,
    )
    assert _should_guard(finding, settings) is False


@pytest.mark.asyncio
async def test_section_compare_rate_limit_retry(monkeypatch):
    from review_agent.schemas.compliance_llm import ComplianceLLMResult
    from review_agent.schemas.section_compare import BatchSectionCompareLLMResult, SectionCompareItem
    from review_agent.services.section_compare_llm import _invoke_single_section_compare_with_rate_retry

    section = _section("7")
    calls = {"n": 0}
    slept = {"delay": 0.0}

    async def _fake_sleep(delay: float) -> None:
        slept["delay"] = delay

    async def _fake_invoke(*_args, **_kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError('Error response 429 while fetching: rate_limited code 1300')
        return BatchSectionCompareLLMResult(
            items=[
                SectionCompareItem(
                    section_id="7",
                    dimension_label="Audit",
                    status=ComplianceStatus.COMPLIANT,
                    severity=Severity.INFO,
                    contract_quote="Audit rights apply.",
                    policy_quote="Vendor audit rights per security policy.",
                    rationale="Aligned.",
                    confidence=0.9,
                )
            ]
        )

    monkeypatch.setattr(
        "review_agent.services.section_compare_llm._invoke_compare_batch",
        _fake_invoke,
    )
    monkeypatch.setattr("review_agent.services.section_compare_llm.asyncio.sleep", _fake_sleep)

    cfg = ReviewSettings(
        compare_rate_limit_retry_enabled=True,
        compare_rate_limit_retry_delay_seconds=8.0,
        compare_rate_limit_retry_max_per_section=1,
    )
    items = await _invoke_single_section_compare_with_rate_retry(
        section,
        {"7": []},
        contract_type="msa",
        memory_context="",
        single_ctx="",
        extra_context_by_section=None,
        cfg=cfg,
        playbook_hints_by_document=None,
        categories_by_section=None,
    )
    assert calls["n"] == 2
    assert slept["delay"] == 8.0
    assert len(items) == 1
    assert items[0].status == ComplianceStatus.COMPLIANT
