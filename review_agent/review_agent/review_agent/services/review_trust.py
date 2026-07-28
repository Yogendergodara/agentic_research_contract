"""Derive API trust fields from existing coverage summary (Phase 0)."""

from __future__ import annotations

from typing import Any

from document_core.schemas.compliance import ReviewReport
from review_agent.schemas.review_artifact import ReviewArtifact
from review_agent.services.review_coverage_summary import summarize_review_coverage
from review_agent.services.review_trust_precedence import compute_response_usable_case2


def derive_review_trust_fields(
    *,
    report: ReviewReport,
    artifact: ReviewArtifact,
) -> dict[str, Any]:
    """Map coverage + F5/F6 status to incomplete/degraded/response_usable."""
    coverage = summarize_review_coverage(report=report, artifact=artifact)
    incomplete = coverage.is_incomplete
    incomplete_reasons = list(coverage.incomplete_reasons)

    degraded_reasons: list[str] = []
    obligations_status = str(artifact.obligations_status or "empty")
    counsel_status = str(artifact.counsel_highlights_status or "empty")
    if obligations_status in ("degraded", "error"):
        degraded_reasons.append(f"obligations_status={obligations_status}")
    if counsel_status == "error":
        degraded_reasons.append(f"counsel_highlights_status={counsel_status}")

    degraded = bool(degraded_reasons)
    response_usable = compute_response_usable_case2(
        incomplete=incomplete,
        degraded=degraded,
    )

    return {
        "incomplete": incomplete,
        "incomplete_reasons": incomplete_reasons,
        "degraded": degraded,
        "degraded_reasons": degraded_reasons,
        "response_usable": response_usable,
    }
