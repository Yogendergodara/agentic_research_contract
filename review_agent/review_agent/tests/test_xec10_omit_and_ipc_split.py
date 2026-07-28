"""Tests for A0/A0b omit-reason + A2 soft allowlist (default OFF) + IPC split."""

from __future__ import annotations

import uuid

import pytest
from document_core.schemas.chunk import ChunkRole, DocumentKind, IndexedChunk
from document_core.schemas.compliance import (
    ComplianceFinding,
    ComplianceStatus,
    ReviewReport,
    Severity,
)
from review_agent.config import ReviewSettings
from review_agent.reports.generator import render_markdown_report
from review_agent.schemas.review_artifact import (
    RetrievalAuditRow,
    ReviewArtifact,
    SectionAuditRow,
)
from review_agent.schemas.section_compare import SectionCompareItem
from review_agent.services.ipc_volume_split import classify_ipc_finding_split, split_ipc_findings
from review_agent.services.obligation_boilerplate import infer_boilerplate_title_token
from review_agent.services.review_coverage_summary import apply_authoritative_compare_coverage
from review_agent.services.section_classifier import classify_sections_batch
from review_agent.services.section_omit_reason import (
    decision_bucket_for_row,
    legal_materiality_for_title,
    parse_soft_compare_type_allowlist,
    resolve_omit_reason,
    soft_type_allowlisted,
)


def _section(title: str, text: str = "body", section_id: str = "1") -> IndexedChunk:
    return IndexedChunk(
        chunk_id=f"c-{section_id}",
        document_id=uuid.uuid4(),
        tenant_id="demo",
        kind=DocumentKind.CONTRACT,
        chunk_role=ChunkRole.PARENT,
        section_id=section_id,
        section_path=section_id,
        title=title,
        text=text,
    )


def test_title_token_normalized_not_exact_title():
    assert infer_boilerplate_title_token("10.5 Notices") == "notices"
    assert infer_boilerplate_title_token("10.6 Assignment") == "assignment"
    assert infer_boilerplate_title_token("10.2 Entire Agreement") == "entire_agreement"
    assert infer_boilerplate_title_token("10.7 Counterparts") == "counterparts"


def test_legal_materiality_hard_vs_soft():
    assert legal_materiality_for_title("10.5 Notices") == "soft"
    assert legal_materiality_for_title("10.6 Assignment") == "soft"
    assert legal_materiality_for_title("10.7 Counterparts") == "hard"
    assert legal_materiality_for_title("10.3 Severability") == "hard"
    assert legal_materiality_for_title("2.1 Non-Disclosure") == "substantive"


def test_soft_allowlist_default_off():
    assert not soft_type_allowlisted(
        "10.5 Notices",
        settings_allowlist="notices,assignment",
        enabled=False,
    )
    assert soft_type_allowlisted(
        "10.5 Notices",
        settings_allowlist="notices,assignment",
        enabled=True,
    )
    assert "notices" in parse_soft_compare_type_allowlist("notices, assignment")


def test_omit_reason_and_buckets():
    assert (
        resolve_omit_reason(
            section_id="10.2",
            title="10.2 Entire Agreement",
            compared=False,
            policy_hit_count=10,
            classify_warning="boilerplate_skip",
        )
        == "boilerplate_soft_pending_counsel"
    )
    assert (
        resolve_omit_reason(
            section_id="10.7",
            title="10.7 Counterparts",
            compared=False,
            policy_hit_count=10,
            classify_warning="boilerplate_skip",
        )
        == "boilerplate_hard_skip"
    )
    assert (
        decision_bucket_for_row(
            omit_reason="boilerplate_soft_pending_counsel",
            materiality="soft",
            compared=False,
            policy_hit_count=10,
            recovery_promoted=True,
            all_hits_incompatible=False,
        )
        == "a2_force_compare_candidate"
    )


@pytest.mark.asyncio
async def test_soft_allowlist_classifies_notices_when_enabled():
    section = _section(
        "10.5 Notices",
        "All notices shall be in writing.",
        section_id="10.5",
    )
    off = ReviewSettings(
        gap_boilerplate_skip_compare=True,
        gap_boilerplate_soft_type_allowlist_compare=False,
    )
    results_off = await classify_sections_batch([section], settings=off)
    assert results_off["10.5"].substantive is False
    assert results_off["10.5"].classify_warning == "boilerplate_skip"

    on = ReviewSettings(
        gap_boilerplate_skip_compare=True,
        gap_boilerplate_soft_type_allowlist_compare=True,
        gap_boilerplate_soft_compare_types="notices,assignment",
    )
    results_on = await classify_sections_batch([section], settings=on)
    assert results_on["10.5"].substantive is True
    assert results_on["10.5"].classify_warning == "soft_boilerplate_allowlist=notices"


def test_apply_coverage_emits_section_omit_reasons():
    artifact = ReviewArtifact(
        run_id="run-omit",
        tenant_id="demo",
        contract_document_id=str(uuid.uuid4()),
        contract_title="Xec",
        sections=[
            SectionAuditRow(section_id="10.2", title="10.2 Entire Agreement"),
            SectionAuditRow(section_id="10.7", title="10.7 Counterparts"),
            SectionAuditRow(section_id="1", title="1. Definitions"),
        ],
        compare_items=[
            SectionCompareItem(
                section_id="1",
                dimension_label="Defs",
                status=ComplianceStatus.COMPLIANT,
                severity=Severity.INFO,
                rationale="compare path ok",
                confidence=0.9,
            )
        ],
        retrieval=[
            RetrievalAuditRow(
                section_id="10.2",
                categories=["general"],
                hit_count=3,
                retrieval_meta={"classify_warning": "boilerplate_skip"},
            ),
            RetrievalAuditRow(
                section_id="10.7",
                categories=["general"],
                hit_count=2,
                retrieval_meta={"classify_warning": "boilerplate_skip"},
            ),
        ],
        compliance_stats={},
        section_coverage={},
    )
    findings = [
        ComplianceFinding(
            finding_id=str(uuid.uuid4()),
            dimension_id="entire_agreement",
            dimension_label="Entire Agreement",
            status=ComplianceStatus.INSUFFICIENT_POLICY_CONTEXT,
            severity=Severity.INFO,
            contract_section_id="10.2",
            rationale="ipc stub",
            metadata={"source": "obligation_ipc"},
        )
    ]
    updated, coverage_meta, stats = apply_authoritative_compare_coverage(
        artifact=artifact,
        findings=findings,
        coverage_meta={},
        compliance_stats={},
    )
    omit = coverage_meta["section_omit_reasons"]
    assert omit["10.2"]["omit_reason"] == "boilerplate_soft_pending_counsel"
    assert omit["10.7"]["omit_reason"] == "boilerplate_hard_skip"
    assert "10.2" not in coverage_meta["compared_section_ids"]
    assert stats["omit_boilerplate_soft_counsel_count"] == 1
    assert stats["omit_boilerplate_hard_count"] >= 1

    report = ReviewReport(
        tenant_id="demo",
        contract_document_id=uuid.uuid4(),
        contract_title="Xec",
        findings=findings,
    )
    md = render_markdown_report(report, artifact=updated)
    assert "Omitted as soft boilerplate" in md or "Omitted as hard boilerplate" in md


def test_ipc_split_boilerplate_vs_missing():
    rows = split_ipc_findings(
        [
            {
                "status": "INSUFFICIENT_POLICY_CONTEXT",
                "contract_section_id": "10.2",
                "dimension_label": "10.2 Entire Agreement",
                "metadata": {"source": "obligation_ipc", "evidence_reason": "routing_or_skip"},
            },
            {
                "status": "INSUFFICIENT_POLICY_CONTEXT",
                "contract_section_id": "4",
                "dimension_label": "Intellectual Property",
                "metadata": {"source": "obligation_ipc", "evidence_reason": "no_hits"},
            },
        ],
        section_title_by_id={
            "10.2": "10.2 Entire Agreement",
            "4": "4. Intellectual Property",
        },
        omit_reason_by_id={"10.2": "boilerplate_soft_pending_counsel"},
    )
    assert rows["counts"]["boilerplate_related"] >= 1
    assert rows["counts"]["missing_policy"] >= 1
    assert classify_ipc_finding_split(
        {
            "metadata": {"source": "obligation_ipc", "evidence_reason": "no_hits"},
            "dimension_label": "IP",
        },
        section_title="4. Intellectual Property",
    ) == "missing_policy"


def test_a2_flags_default_on_after_full4_gate():
    s = ReviewSettings()
    assert s.gap_boilerplate_soft_type_allowlist_compare is True
    assert s.gap_boilerplate_force_compare_compatible_hits_only is True
    assert s.gap_boilerplate_skip_compare is True
    assert "entire_agreement" in s.gap_boilerplate_soft_compare_types
    assert "assignment" in s.gap_boilerplate_soft_compare_types
    assert "notices" in s.gap_boilerplate_soft_compare_types


def test_a2_kill_switch_via_settings():
    s = ReviewSettings(gap_boilerplate_soft_type_allowlist_compare=False)
    assert s.gap_boilerplate_soft_type_allowlist_compare is False
    assert not soft_type_allowlisted(
        "10.5 Notices",
        settings_allowlist=s.gap_boilerplate_soft_compare_types,
        enabled=s.gap_boilerplate_soft_type_allowlist_compare,
    )
