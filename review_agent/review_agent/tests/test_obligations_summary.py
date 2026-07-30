"""Tests for Feature 6 — obligations summary in report artifact."""

from __future__ import annotations

import uuid

from document_core.schemas.compliance import ComplianceFinding, ComplianceStatus, ReviewReport, Severity
from document_core.schemas.chunk import ChunkRole, DocumentKind, IndexedChunk
from review_agent.config import ReviewSettings
from review_agent.reports.generator import render_markdown_report
from review_agent.schemas.review_artifact import ObligationSummaryItem, ReviewArtifact
from review_agent.services.obligations_summary import build_obligations_summary
from review_agent.services.review_artifact import build_review_artifact


def _obligation(
    *,
    obligation_id: str = "ob-1",
    section_id: str = "8.2",
    text: str = "Vendor shall indemnify Client.",
    is_boilerplate: bool = False,
    obligation_type: str = "indemnity",
) -> dict:
    return {
        "obligation_id": obligation_id,
        "section_id": section_id,
        "text": text,
        "char_start": 0,
        "char_end": len(text),
        "obligation_type": obligation_type,
        "is_boilerplate": is_boilerplate,
        "extract_source": "llm",
    }


def test_obligations_summary_filters_boilerplate():
    state = {
        "obligations": [
            _obligation(text="Real duty."),
            _obligation(obligation_id="ob-2", text="Definitions.", is_boilerplate=True),
        ],
        "obligation_extract_stats": {},
        "contract_sections": [{"section_id": "8.2", "title": "Indemnity"}],
    }
    items, status, truncated = build_obligations_summary(
        state,  # type: ignore[arg-type]
        settings=ReviewSettings(),
    )
    assert len(items) == 1
    assert items[0].text == "Real duty."
    assert status == "ok"
    assert truncated is False


def test_obligations_summary_dedupe_and_cap():
    state = {
        "obligations": [
            _obligation(obligation_id="ob-a", text="Same text."),
            _obligation(obligation_id="ob-b", text="Same text."),
            _obligation(obligation_id="ob-c", section_id="9.1", text="Other duty."),
        ],
        "obligation_extract_stats": {},
    }
    items, status, truncated = build_obligations_summary(
        state,  # type: ignore[arg-type]
        settings=ReviewSettings(obligations_summary_max_items=1),
    )
    assert len(items) == 1
    assert truncated is True
    assert status == "ok"


def test_obligations_summary_skipped_when_disabled():
    state = {"obligations": [_obligation()], "obligation_extract_stats": {}}
    items, status, truncated = build_obligations_summary(
        state,  # type: ignore[arg-type]
        settings=ReviewSettings(obligations_summary_enabled=False),
    )
    assert items == []
    assert status == "skipped"
    assert truncated is False


def test_obligations_summary_empty_after_filter():
    state = {
        "obligations": [_obligation(is_boilerplate=True)],
        "obligation_extract_stats": {},
    }
    items, status, _ = build_obligations_summary(
        state,  # type: ignore[arg-type]
        settings=ReviewSettings(),
    )
    assert items == []
    assert status == "empty"


def test_build_artifact_includes_obligations_summary():
    section = IndexedChunk(
        chunk_id="8.2:p",
        document_id=uuid.uuid4(),
        tenant_id="demo",
        kind=DocumentKind.CONTRACT,
        chunk_role=ChunkRole.PARENT,
        section_id="8.2",
        section_path="8.2",
        title="Indemnity",
        text="Vendor shall indemnify Client for third-party claims.",
    )
    state = {
        "tenant_id": "demo",
        "thread_id": "run-1",
        "obligations": [_obligation()],
        "obligation_extract_stats": {},
        "section_review_sections": [section.model_dump(mode="json")],
        "grounded_findings": [],
        "section_retrieval_by_id": {},
        "section_compare_items": [],
    }
    artifact = build_review_artifact(state)  # type: ignore[arg-type]
    assert len(artifact.obligations_summary) == 1
    assert artifact.obligations_status == "ok"
    assert artifact.obligations_summary[0].section_title == "Indemnity"


def test_report_obligations_section_after_findings():
    artifact = ReviewArtifact(
        run_id="run-1",
        tenant_id="demo",
        contract_document_id=str(uuid.uuid4()),
        contract_title="MSA",
        obligations_summary=[
            ObligationSummaryItem(
                obligation_id="ob-1",
                section_id="8.2",
                section_title="Indemnity",
                obligation_type="indemnity",
                text="Vendor shall indemnify Client.",
            )
        ],
        obligations_status="ok",
    )
    report = ReviewReport(
        tenant_id="demo",
        contract_document_id=uuid.uuid4(),
        contract_title="MSA",
        findings=[
            ComplianceFinding(
                finding_id="f1",
                dimension_id="s1:x",
                dimension_label="Liability",
                status=ComplianceStatus.COMPLIANT,
                severity=Severity.INFO,
                contract_section_id="s1",
                rationale="ok",
            )
        ],
    )
    md = render_markdown_report(report, artifact=artifact)
    findings_pos = md.index("## 2. Findings")
    obligations_pos = md.index("### Key contract obligations")
    assert findings_pos < obligations_pos
    assert "Vendor shall indemnify Client." in md
    assert "## 5. Pipeline / Reliability Appendix" not in md
    assert "## 5. Final Disclaimer" in md


def test_linked_finding_ids_from_metadata():
    finding = ComplianceFinding(
        finding_id="f-ob",
        dimension_id="8.2:x",
        dimension_label="Indemnity",
        status=ComplianceStatus.NON_COMPLIANT,
        severity=Severity.IMPORTANT,
        contract_section_id="8.2",
        rationale="gap",
        metadata={"obligation_id": "ob-1"},
    )
    state = {
        "obligations": [_obligation()],
        "obligation_extract_stats": {},
    }
    items, _, _ = build_obligations_summary(
        state,  # type: ignore[arg-type]
        findings=[finding],
        settings=ReviewSettings(),
    )
    assert items[0].linked_finding_ids == ["f-ob"]
