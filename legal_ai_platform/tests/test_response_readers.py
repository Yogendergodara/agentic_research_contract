"""Tests for review_orch.response_readers (Phase 3 harness contract)."""

from __future__ import annotations

from legal_ai_platform.models.agent import AgentResponse
from legal_ai_platform.review_orch.response_readers import (
    findings_total,
    response_error,
    response_error_code,
    response_failure_fields,
)


def test_findings_total_prefers_counts():
    resp = AgentResponse(
        agent="review",
        task_type="review",
        artifacts={
            "findings_counts": {"total": 3, "critical": 1},
            "report": {"findings": [{"finding_id": "f1"}]},
        },
    )
    assert findings_total(resp) == 3


def test_findings_total_falls_back_to_report():
    resp = AgentResponse(
        agent="review",
        task_type="review",
        artifacts={"report": {"findings": [{"finding_id": "f1"}, {"finding_id": "f2"}]}},
    )
    assert findings_total(resp) == 2


def test_failure_fields_top_level():
    resp = AgentResponse(
        agent="review",
        task_type="review",
        success=False,
        error="preflight failed: policy not found",
        error_code="REVIEW_PREFLIGHT_FAILED",
        artifacts={"error_code": "REVIEW_PREFLIGHT_FAILED"},
    )
    err, code = response_failure_fields(resp)
    assert err == "preflight failed: policy not found"
    assert code == "REVIEW_PREFLIGHT_FAILED"


def test_error_code_from_artifacts_when_top_level_missing():
    resp = AgentResponse(
        agent="review",
        task_type="review",
        success=False,
        error="review produced no report",
        artifacts={"error_code": "REVIEW_NO_REPORT"},
    )
    assert response_error_code(resp) == "REVIEW_NO_REPORT"
    assert response_error(resp) == "review produced no report"
