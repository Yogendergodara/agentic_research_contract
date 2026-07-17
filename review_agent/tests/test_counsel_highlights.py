"""Tests for Feature 5 — counsel highlights / worth seeing."""

from __future__ import annotations

import json
import uuid
from unittest.mock import AsyncMock, patch

import pytest

from document_core.schemas.compliance import ComplianceFinding, ComplianceStatus, ReviewReport, Severity
from review_agent.config import ReviewSettings
from review_agent.graph.counsel_highlights_nodes import counsel_highlights_node
from review_agent.reports.generator import render_markdown_report
from review_agent.schemas.review_artifact import (
    CounselHighlightItem,
    ObligationSummaryItem,
    ReviewArtifact,
)
from review_agent.services.counsel_highlights_llm import (
    BatchCounselHighlightsResult,
    CounselHighlightLLMItem,
    run_counsel_highlights,
)

_JSON_DECODE_ERR = json.JSONDecodeError("Expecting value", "", 0)


def _obligation(
    *,
    obligation_id: str = "8.2-o0",
    section_id: str = "8.2",
    text: str = "Vendor shall indemnify Client against all third-party claims.",
    is_boilerplate: bool = False,
) -> dict:
    return {
        "obligation_id": obligation_id,
        "section_id": section_id,
        "text": text,
        "obligation_type": "indemnity",
        "is_boilerplate": is_boilerplate,
        "extract_source": "llm",
    }


@pytest.mark.asyncio
async def test_counsel_highlights_grounding_drops_bad_quotes():
    mock_result = BatchCounselHighlightsResult(
        items=[
            CounselHighlightLLMItem(
                highlight_id="ch-1",
                section_id="8.2",
                obligation_id="8.2-o0",
                topic="Indemnity",
                contract_quote="invented quote not in text",
                why_it_matters="Broad scope.",
                suggestion="Review carve-outs.",
                severity="important",
            )
        ]
    )
    state = {"obligations": [_obligation()]}

    with patch(
        "review_agent.services.counsel_highlights_llm.get_review_model",
        return_value=object(),
    ), patch(
        "review_agent.services.counsel_highlights_llm.invoke_structured",
        new_callable=AsyncMock,
        return_value=mock_result,
    ):
        items, status, stats, _warnings = await run_counsel_highlights(
            state,  # type: ignore[arg-type]
            settings=ReviewSettings(),
        )

    assert items == []
    assert status == "empty"
    assert stats.get("ungrounded_dropped") == 1


@pytest.mark.asyncio
async def test_counsel_highlights_soft_fail():
    state = {"obligations": [_obligation()]}

    with patch(
        "review_agent.services.counsel_highlights_llm.get_review_model",
        return_value=object(),
    ), patch(
        "review_agent.services.counsel_highlights_llm.invoke_structured",
        new_callable=AsyncMock,
        side_effect=RuntimeError("llm down"),
    ):
        items, status, stats, warnings = await run_counsel_highlights(
            state,  # type: ignore[arg-type]
            settings=ReviewSettings(),
        )

    assert items == []
    assert status == "empty"
    assert stats.get("llm_soft_fail") is True
    assert "llm_error" in stats
    assert warnings


@pytest.mark.asyncio
async def test_duplicate_non_compliant_skipped():
    mock_result = BatchCounselHighlightsResult(
        items=[
            CounselHighlightLLMItem(
                highlight_id="ch-1",
                section_id="8.2",
                obligation_id="8.2-o0",
                topic="Indemnity",
                contract_quote="Vendor shall indemnify Client against all third-party claims.",
                why_it_matters="Broad scope.",
                suggestion="Review carve-outs.",
                severity="important",
            )
        ]
    )
    findings = [
        ComplianceFinding(
            finding_id="f-gap",
            dimension_id="8.2:x",
            dimension_label="Indemnity",
            status=ComplianceStatus.NON_COMPLIANT,
            severity=Severity.IMPORTANT,
            contract_section_id="8.2",
            rationale="gap",
        )
    ]
    state = {"obligations": [_obligation()], "grounded_findings": findings}

    with patch(
        "review_agent.services.counsel_highlights_llm.get_review_model",
        return_value=object(),
    ), patch(
        "review_agent.services.counsel_highlights_llm.invoke_structured",
        new_callable=AsyncMock,
        return_value=mock_result,
    ):
        items, status, stats, _ = await run_counsel_highlights(
            state,  # type: ignore[arg-type]
            findings=findings,
            settings=ReviewSettings(),
        )

    assert items == []
    assert status == "empty"
    assert stats.get("duplicate_finding_dropped") == 1


@pytest.mark.asyncio
async def test_counsel_highlights_node_soft_fail_returns_empty():
    with patch(
        "review_agent.graph.counsel_highlights_nodes.run_counsel_highlights",
        new_callable=AsyncMock,
        side_effect=RuntimeError("node boom"),
    ):
        out = await counsel_highlights_node(
            {"obligations": [_obligation()]},  # type: ignore[arg-type]
            client=None,  # type: ignore[arg-type]
        )
    assert out["counsel_highlights"] == []
    assert out["counsel_highlights_status"] == "empty"
    assert out["counsel_highlights_stats"].get("llm_soft_fail") is True


@pytest.mark.asyncio
async def test_counsel_highlights_skipped_when_disabled():
    with patch(
        "review_agent.graph.counsel_highlights_nodes.get_settings",
        lambda: ReviewSettings(counsel_highlights_enabled=False),
    ):
        out = await counsel_highlights_node(
            {"obligations": [_obligation()]},  # type: ignore[arg-type]
            client=None,  # type: ignore[arg-type]
        )
    assert out["counsel_highlights_status"] == "skipped"
    assert out["counsel_highlights"] == []


@pytest.mark.asyncio
async def test_counsel_highlights_ok_with_grounded_quote():
    mock_result = BatchCounselHighlightsResult(
        items=[
            CounselHighlightLLMItem(
                highlight_id="ch-1",
                section_id="8.2",
                obligation_id="8.2-o0",
                topic="Indemnity",
                contract_quote="Vendor shall indemnify Client against all third-party claims.",
                why_it_matters="Broad scope may warrant review.",
                suggestion="Check mutual indemnity and caps.",
                severity="important",
            )
        ]
    )
    state = {"obligations": [_obligation()]}

    with patch(
        "review_agent.services.counsel_highlights_llm.get_review_model",
        return_value=object(),
    ), patch(
        "review_agent.services.counsel_highlights_llm.invoke_structured",
        new_callable=AsyncMock,
        return_value=mock_result,
    ):
        items, status, _, _ = await run_counsel_highlights(
            state,  # type: ignore[arg-type]
            settings=ReviewSettings(),
        )

    assert len(items) == 1
    assert status == "ok"
    assert items[0].grounded is True


def test_report_section_order_worth_seeing():
    artifact = ReviewArtifact(
        run_id="run-1",
        tenant_id="demo",
        contract_document_id=str(uuid.uuid4()),
        contract_title="MSA",
        obligations_summary=[
            ObligationSummaryItem(
                obligation_id="ob-1",
                section_id="8.2",
                text="Vendor shall indemnify Client.",
            )
        ],
        obligations_status="ok",
        counsel_highlights=[
            CounselHighlightItem(
                highlight_id="ch-1",
                section_id="8.2",
                topic="Indemnity scope",
                contract_quote="Vendor shall indemnify Client.",
                why_it_matters="Broad language.",
                suggestion="Review caps.",
                severity="important",
            )
        ],
        counsel_highlights_status="ok",
    )
    report = ReviewReport(
        tenant_id="demo",
        contract_document_id=uuid.uuid4(),
        contract_title="MSA",
        findings=[],
    )
    md = render_markdown_report(report, artifact=artifact)
    findings_pos = md.index("## Findings")
    obligations_pos = md.index("## Key contract obligations")
    worth_pos = md.index("## Worth seeing")
    ops_pos = md.index("## Pipeline operations")
    assert findings_pos < obligations_pos < worth_pos < ops_pos
    assert "not legal advice" in md


@pytest.mark.asyncio
async def test_empty_obligations_yields_empty_highlights():
    items, status, _, _ = await run_counsel_highlights(
        {"obligations": []},  # type: ignore[arg-type]
        settings=ReviewSettings(),
    )
    assert items == []
    assert status == "empty"


@pytest.mark.asyncio
async def test_counsel_highlights_empty_json_soft_fail_quiet(caplog: pytest.LogCaptureFixture):
    state = {"obligations": [_obligation()]}

    with caplog.at_level("WARNING"), patch(
        "review_agent.services.counsel_highlights_llm.get_review_model",
        return_value=object(),
    ), patch(
        "review_agent.services.counsel_highlights_llm.invoke_structured",
        new_callable=AsyncMock,
        side_effect=_JSON_DECODE_ERR,
    ):
        items, status, stats, _warnings = await run_counsel_highlights(
            state,  # type: ignore[arg-type]
            settings=ReviewSettings(counsel_highlights_parse_retry=True),
        )

    assert items == []
    assert status == "empty"
    assert stats.get("llm_soft_fail") is True
    assert stats.get("llm_parse_retries") == 1
    assert stats.get("llm_empty_response") is True
    assert "counsel_highlights soft-fail" in caplog.text
    assert "Traceback" not in caplog.text


@pytest.mark.asyncio
async def test_counsel_highlights_runtime_error_logs_traceback(caplog: pytest.LogCaptureFixture):
    state = {"obligations": [_obligation()]}

    with caplog.at_level("WARNING"), patch(
        "review_agent.services.counsel_highlights_llm.get_review_model",
        return_value=object(),
    ), patch(
        "review_agent.services.counsel_highlights_llm.invoke_structured",
        new_callable=AsyncMock,
        side_effect=RuntimeError("llm down"),
    ):
        items, status, stats, _ = await run_counsel_highlights(
            state,  # type: ignore[arg-type]
            settings=ReviewSettings(counsel_highlights_parse_retry=False),
        )

    assert items == []
    assert status == "empty"
    assert stats.get("llm_soft_fail") is True
    assert "counsel_highlights LLM failed" in caplog.text
    assert "Traceback" in caplog.text


@pytest.mark.asyncio
async def test_counsel_highlights_retry_succeeds_second_attempt():
    mock_result = BatchCounselHighlightsResult(
        items=[
            CounselHighlightLLMItem(
                highlight_id="ch-1",
                section_id="8.2",
                obligation_id="8.2-o0",
                topic="Indemnity",
                contract_quote="Vendor shall indemnify Client against all third-party claims.",
                why_it_matters="Broad scope may warrant review.",
                suggestion="Check mutual indemnity and caps.",
                severity="important",
            )
        ]
    )
    state = {"obligations": [_obligation()]}

    with patch(
        "review_agent.services.counsel_highlights_llm.get_review_model",
        return_value=object(),
    ), patch(
        "review_agent.services.counsel_highlights_llm.invoke_structured",
        new_callable=AsyncMock,
        side_effect=[_JSON_DECODE_ERR, mock_result],
    ):
        items, status, stats, _ = await run_counsel_highlights(
            state,  # type: ignore[arg-type]
            settings=ReviewSettings(counsel_highlights_parse_retry=True),
        )

    assert len(items) == 1
    assert status == "ok"
    assert stats.get("llm_parse_retries") == 1


@pytest.mark.asyncio
async def test_counsel_highlights_rate_limit_not_soft_failed():
    state = {"obligations": [_obligation()]}
    rate_exc = RuntimeError("rate_limited code 1300")

    with patch(
        "review_agent.services.counsel_highlights_llm.get_review_model",
        return_value=object(),
    ), patch(
        "review_agent.services.counsel_highlights_llm.invoke_structured",
        new_callable=AsyncMock,
        side_effect=rate_exc,
    ), pytest.raises(RuntimeError, match="rate_limited"):
        await run_counsel_highlights(
            state,  # type: ignore[arg-type]
            settings=ReviewSettings(),
        )


@pytest.mark.asyncio
async def test_counsel_highlights_empty_body_no_counsel_retry():
    state = {"obligations": [_obligation()]}
    empty_body = ValueError("LLM returned empty body")

    with patch(
        "review_agent.services.counsel_highlights_llm.get_review_model",
        return_value=object(),
    ), patch(
        "review_agent.services.counsel_highlights_llm.invoke_structured",
        new_callable=AsyncMock,
        side_effect=empty_body,
    ) as mock_invoke:
        items, status, stats, _ = await run_counsel_highlights(
            state,  # type: ignore[arg-type]
            settings=ReviewSettings(counsel_highlights_parse_retry=True),
        )

    assert mock_invoke.await_count == 1
    assert items == []
    assert status == "empty"
    assert stats.get("llm_soft_fail") is True
    assert stats.get("llm_empty_response") is True
    assert "llm_parse_retries" not in stats
