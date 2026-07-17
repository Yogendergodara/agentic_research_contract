"""Tests for fail-closed LLM report summary validation (Phase 4 A4)."""

from __future__ import annotations

import uuid
from unittest.mock import AsyncMock

import pytest

from document_core.schemas.chunk import DocumentKind, IngestResult, StructureConfidence
from document_core.schemas.compliance import ComplianceFinding, ComplianceStatus, ReviewReport, Severity
from review_agent.config import ReviewSettings
from review_agent.graph.nodes import report_node
from review_agent.reports.summary_llm import (
    maybe_llm_summary_paragraph,
    validate_summary_paragraph,
)


def _finding(label: str) -> ComplianceFinding:
    return ComplianceFinding(
        finding_id="f1",
        dimension_id="s1:x",
        dimension_label=label,
        status=ComplianceStatus.NON_COMPLIANT,
        severity=Severity.CRITICAL,
        contract_section_id="s1",
        rationale="Issue noted.",
    )


def test_validate_summary_paragraph_accepts_grounded_labels():
    findings = [_finding("Liability Cap"), _finding("Indemnity Scope")]
    paragraph = "Review flagged Liability Cap and Indemnity Scope as priority items."
    ok, reason = validate_summary_paragraph(paragraph, findings=findings)
    assert ok is True
    assert reason is None


def test_validate_summary_paragraph_rejects_missing_labels():
    findings = [_finding("Liability Cap"), _finding("Indemnity Scope")]
    paragraph = "Overall the contract needs counsel attention on several topics."
    ok, reason = validate_summary_paragraph(paragraph, findings=findings)
    assert ok is False
    assert reason == "summary lacks grounding tokens"


def test_validate_summary_paragraph_allows_stats_only_when_no_findings():
    ok, reason = validate_summary_paragraph(
        "No compliance findings were produced for this review.",
        findings=[],
    )
    assert ok is True
    assert reason is None


@pytest.mark.asyncio
async def test_maybe_llm_summary_disabled_returns_empty():
    report = ReviewReport(
        tenant_id="demo",
        contract_document_id=uuid.uuid4(),
        contract_title="MSA",
        findings=[_finding("Liability Cap")],
    )
    settings = ReviewSettings(report_llm_summary=False)
    paragraph, warning = await maybe_llm_summary_paragraph(report, settings=settings)
    assert paragraph == ""
    assert warning is None


def _invalid_llm_response() -> object:
    class _Response:
        content = "Overall the contract needs counsel attention on several topics."

    return _Response()


@pytest.mark.asyncio
async def test_maybe_llm_summary_flag_on_invalid_summary_omitted_with_warning(monkeypatch):
    settings = ReviewSettings(report_llm_summary=True)
    mock_model = AsyncMock()
    mock_model.ainvoke = AsyncMock(return_value=_invalid_llm_response())
    monkeypatch.setattr("review_agent.reports.summary_llm.get_review_model", lambda **_kwargs: mock_model)

    report = ReviewReport(
        tenant_id="demo",
        contract_document_id=uuid.uuid4(),
        contract_title="MSA",
        findings=[_finding("Liability Cap"), _finding("Indemnity Scope")],
    )
    paragraph, warning = await maybe_llm_summary_paragraph(report, settings=settings)

    assert paragraph == ""
    assert warning is not None
    assert "LLM summary omitted: validation failed" in warning
    assert "summary lacks grounding tokens" in warning


@pytest.mark.asyncio
async def test_report_node_appends_llm_summary_warning_when_validation_fails(monkeypatch):
    settings = ReviewSettings(report_llm_summary=True, engine_diagnosis_enabled=False)
    monkeypatch.setattr("review_agent.graph.nodes.get_settings", lambda: settings)
    monkeypatch.setattr("review_agent.reports.summary_llm.get_settings", lambda: settings)

    mock_model = AsyncMock()
    mock_model.ainvoke = AsyncMock(return_value=_invalid_llm_response())
    monkeypatch.setattr("review_agent.reports.summary_llm.get_review_model", lambda **_kwargs: mock_model)

    findings = [_finding("Liability Cap"), _finding("Indemnity Scope")]
    ingest = IngestResult(
        document_id=uuid.uuid4(),
        tenant_id="demo",
        kind=DocumentKind.CONTRACT,
        title="MSA",
        parent_count=1,
        child_count=0,
        structure_confidence=StructureConfidence.MEDIUM,
    )
    state = {
        "tenant_id": "demo",
        "contract_title": "MSA",
        "ingest_result": ingest,
        "grounded_findings": findings,
        "warnings": [],
        "compliance_stats": {},
    }

    result = await report_node(state, AsyncMock())
    report = result["report"]

    assert any("LLM summary omitted: validation failed" in warning for warning in report.warnings)
    assert "Overall the contract needs counsel attention" not in (report.summary_markdown or "")
