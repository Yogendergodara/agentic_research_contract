"""Org-level review coverage rollup for executive summary honesty (PCOV-2/6)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from document_core.schemas.compliance import ComplianceFinding, ComplianceStatus, ReviewReport
from review_agent.schemas.review_artifact import ReviewArtifact
from review_agent.services.catalog_gap_recommendations import policy_recommendations_for_categories


@dataclass
class ReviewCoverageSummary:
    sections_reviewable: int = 0
    sections_compared: int = 0
    sections_degraded: int = 0
    compare_failed_count: int = 0
    rate_limit_events: int = 0
    obligation_extract_pct: float | None = None
    policies_discovered: int = 0
    policy_recommendations: list[str] = field(default_factory=list)
    incomplete_reasons: list[str] = field(default_factory=list)

    @property
    def is_incomplete(self) -> bool:
        return bool(self.incomplete_reasons)


def _int_val(data: dict[str, Any], key: str, default: int = 0) -> int:
    raw = data.get(key)
    if raw is None:
        return default
    try:
        return int(raw)
    except (TypeError, ValueError):
        return default


def _collect_policy_recommendations(findings: list[ComplianceFinding]) -> list[str]:
    seen: set[str] = set()
    recs: list[str] = []
    for finding in findings:
        meta = finding.metadata or {}
        gap_type = str(meta.get("gap_type") or "")
        if gap_type not in ("no_policy", "playbook_gap", "compare_omitted", "coverage_gate_ipc"):
            if finding.status != ComplianceStatus.INSUFFICIENT_POLICY_CONTEXT:
                continue
        existing = meta.get("policy_recommendations")
        if isinstance(existing, list):
            for item in existing:
                text = str(item).strip()
                if text and text not in seen:
                    seen.add(text)
                    recs.append(text)
            continue
        categories = list(meta.get("section_categories") or [])
        title = str(meta.get("section_title") or finding.dimension_label or "")
        for hint in policy_recommendations_for_categories(categories, section_title=title):
            if hint not in seen:
                seen.add(hint)
                recs.append(hint)
        if len(recs) >= 6:
            break
    return recs[:6]


def summarize_review_coverage(
    *,
    report: ReviewReport,
    artifact: ReviewArtifact | None = None,
) -> ReviewCoverageSummary:
    """Build coverage summary from artifact ops/stats and findings."""
    summary = ReviewCoverageSummary()
    stats: dict[str, Any] = {}
    ops = artifact.ops if artifact else None
    failed_sections: list[dict[str, Any]] = []

    if artifact:
        stats = dict(artifact.compliance_stats or {})
        failed_sections = list(artifact.degraded_sections or [])
        summary.sections_reviewable = len(artifact.sections)
        summary.policies_discovered = len(
            (artifact.discovery or {}).get("discovered_policy_document_ids") or []
        )
    elif report.metadata:
        summary.sections_reviewable = _int_val(report.metadata, "reviewable_section_count")
        summary.policies_discovered = len(
            report.metadata.get("discovered_policy_document_ids") or []
        )
        stats = dict(report.metadata.get("compliance_stats") or report.metadata)
        failed_sections = list(report.metadata.get("failed_sections") or [])

    section_coverage = dict(
        (artifact.section_coverage if artifact else None) or stats.get("section_coverage") or {}
    )
    summary.sections_compared = _int_val(stats, "sections_compared_unique")
    if not summary.sections_compared:
        summary.sections_compared = _int_val(section_coverage, "compared_count")
    if not summary.sections_compared:
        summary.sections_compared = _int_val(stats, "sections_with_policy")
    if not summary.sections_compared:
        summary.sections_compared = _int_val(stats, "compare_items")

    summary.sections_degraded = (
        ops.degraded_section_count if ops else len(failed_sections)
    )
    summary.rate_limit_events = _int_val(stats, "llm_rate_limit_events")

    expected = _int_val(stats, "extract_sections_expected")
    covered = _int_val(stats, "extract_sections_covered")
    if expected > 0:
        summary.obligation_extract_pct = round(100.0 * covered / expected, 1)

    summary.compare_failed_count = sum(
        1
        for finding in report.findings
        if (finding.metadata or {}).get("gap_type") == "compare_failed"
        or (finding.metadata or {}).get("unclear_reason") == "compare_failed"
    )
    if not summary.compare_failed_count and stats.get("section_compare_failed"):
        summary.compare_failed_count = max(1, summary.sections_degraded)

    summary.policy_recommendations = _collect_policy_recommendations(report.findings)

    section_compare_branch_failed = bool(stats.get("section_compare_failed"))
    grounding_branch_failed = bool(stats.get("grounding_fail_open"))
    obligation_compare_branch_failed = bool(
        stats.get("obligation_compare_failed") or stats.get("obligation_compare_degraded")
    )

    if section_compare_branch_failed:
        summary.incomplete_reasons.append("section compare branch failed (fail-open)")
    if grounding_branch_failed:
        summary.incomplete_reasons.append("grounding branch failed (fail-open)")
    if obligation_compare_branch_failed:
        dropped = _int_val(stats, "obligation_compare_dropped_count")
        if dropped > 0:
            summary.incomplete_reasons.append(
                f"obligation compare branch failed (fail-open, {dropped} obligation(s) not compared)"
            )
        else:
            summary.incomplete_reasons.append("obligation compare branch failed (fail-open)")

    if summary.sections_degraded > 0:
        summary.incomplete_reasons.append(
            f"{summary.sections_degraded} section(s) degraded (retrieval/compare failure)"
        )
    if summary.compare_failed_count > 0 and not section_compare_branch_failed:
        summary.incomplete_reasons.append(
            f"{summary.compare_failed_count} section compare failure(s)"
        )
    if summary.rate_limit_events >= 3:
        summary.incomplete_reasons.append(
            f"{summary.rate_limit_events} LLM rate-limit event(s) during review"
        )
    # Request-scoped reviews use explicit policy_document_ids; sections without
    # in-scope policy hits are expected no_policy gaps (already in findings),
    # not pipeline incompleteness. Indexed path keeps strict coverage-gap check.
    scope_mode = str(stats.get("discovery_scope_mode") or "").strip().lower()
    if (
        scope_mode != "request"
        and summary.sections_reviewable > 0
        and summary.sections_compared > 0
        and summary.sections_compared < summary.sections_reviewable
        and summary.sections_degraded == 0
    ):
        gap = summary.sections_reviewable - summary.sections_compared
        if gap > 0:
            summary.incomplete_reasons.append(
                f"{gap} reviewable section(s) without compare findings"
            )
    if summary.obligation_extract_pct is not None and summary.obligation_extract_pct < 80.0:
        summary.incomplete_reasons.append(
            f"obligation extract coverage {summary.obligation_extract_pct}% (<80%)"
        )

    return summary
