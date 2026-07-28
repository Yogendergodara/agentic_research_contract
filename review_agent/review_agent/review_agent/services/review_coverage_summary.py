"""Org-level review coverage rollup for executive summary honesty (PCOV-2/6)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from document_core.schemas.compliance import ComplianceFinding, ComplianceStatus, ReviewReport
from review_agent.schemas.review_artifact import ReviewArtifact
from review_agent.schemas.section_compare import SectionCompareItem
from review_agent.services.catalog_gap_recommendations import policy_recommendations_for_categories
from review_agent.services.recovery_gap_candidates import list_sections_with_compare_findings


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
    compared_section_ids: list[str] = field(default_factory=list)
    omitted_section_ids: list[str] = field(default_factory=list)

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


def _as_str_id_list(raw: Any) -> list[str] | None:
    """Return cleaned ID list when value is a list; None if key value is not a list."""
    if not isinstance(raw, list):
        return None
    out: list[str] = []
    seen: set[str] = set()
    for item in raw:
        sid = str(item or "").strip()
        if not sid or sid in seen:
            continue
        seen.add(sid)
        out.append(sid)
    return out


def collect_policy_recommendations(findings: list[ComplianceFinding]) -> list[str]:
    """Public collector for artifact + coverage (IPC / gap findings → policy hints)."""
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


def _collect_policy_recommendations(findings: list[ComplianceFinding]) -> list[str]:
    return collect_policy_recommendations(findings)


def _can_derive_compared_ids(
    *,
    compare_items: list[SectionCompareItem],
    findings: list[ComplianceFinding],
) -> bool:
    """True when derive has real inputs (avoid empty-default beating a legacy unique count)."""
    if compare_items:
        return True
    for finding in findings:
        meta = finding.metadata or {}
        source = str(meta.get("source") or "")
        compliance_mode = str(meta.get("compliance_mode") or "")
        if source in {"playbook_compare", "section_first_final", "obligation_compare"}:
            return True
        if compliance_mode in {"playbook_compare", "section_first_final", "obligation_compare"}:
            return True
    return False


def build_authoritative_compare_coverage(
    *,
    reviewable_ids: list[str],
    compare_items: list[SectionCompareItem],
    findings: list[ComplianceFinding],
) -> dict[str, Any]:
    """Compute entered-compare X/Y ID sets for artifact + stats sync."""
    ordered_reviewable = [str(sid).strip() for sid in reviewable_ids if str(sid).strip()]
    compared_ids = list_sections_with_compare_findings(
        compare_items=compare_items,
        findings=findings,
    )
    compared_set = set(compared_ids)
    omitted_ids = [sid for sid in ordered_reviewable if sid not in compared_set]
    return {
        "reviewable_count": len(ordered_reviewable),
        "compared_count": len(compared_ids),
        "compared_section_ids": compared_ids,
        "omitted_section_ids": omitted_ids,
    }


def apply_authoritative_compare_coverage(
    *,
    artifact: ReviewArtifact,
    findings: list[ComplianceFinding],
    coverage_meta: dict[str, Any],
    compliance_stats: dict[str, Any],
) -> tuple[ReviewArtifact, dict[str, Any], dict[str, Any]]:
    """Sync section_coverage + sections_compared_unique after final findings exist."""
    reviewable_ids = [
        str(row.section_id).strip()
        for row in (artifact.sections or [])
        if str(row.section_id or "").strip()
    ]
    coverage_update = build_authoritative_compare_coverage(
        reviewable_ids=reviewable_ids,
        compare_items=list(artifact.compare_items or []),
        findings=list(findings or []),
    )
    merged_coverage = {**dict(coverage_meta or {}), **coverage_update}
    # Keep prior reviewable_count if sections list was empty but meta had a count.
    if not reviewable_ids and _int_val(coverage_meta, "reviewable_count") > 0:
        merged_coverage["reviewable_count"] = _int_val(coverage_meta, "reviewable_count")

    # A0b — per-omitted-section terminal reason (observability only; no verdict change).
    from review_agent.services.section_omit_reason import build_section_omit_reason_map

    section_title_by_id = {
        str(row.section_id).strip(): str(row.title or row.section_id or "")
        for row in (artifact.sections or [])
        if str(row.section_id or "").strip()
    }
    retrieval_by_id: dict[str, dict[str, Any]] = {}
    for row in list(artifact.retrieval or []):
        if hasattr(row, "model_dump"):
            payload = row.model_dump(mode="json")
        elif isinstance(row, dict):
            payload = row
        else:
            continue
        sid = str(payload.get("section_id") or "").strip()
        if sid:
            retrieval_by_id[sid] = payload
    findings_by_section: dict[str, list[dict[str, Any]]] = {}
    for finding in findings or []:
        sid = str(finding.contract_section_id or "").strip()
        if not sid:
            continue
        if hasattr(finding, "model_dump"):
            findings_by_section.setdefault(sid, []).append(finding.model_dump(mode="json"))
        else:
            findings_by_section.setdefault(sid, []).append(dict(finding))
    promoted_raw = (
        (compliance_stats or {}).get("recovery_compare_omitted_promoted_ids")
        or (coverage_meta or {}).get("recovery_compare_omitted_promoted_ids")
        or []
    )
    promoted_ids = {str(x).strip() for x in promoted_raw if str(x).strip()}
    # Fallback: warnings / stats only have counts; promote set may be absent on older runs.
    omit_map = build_section_omit_reason_map(
        omitted_ids=list(coverage_update.get("omitted_section_ids") or []),
        section_title_by_id=section_title_by_id,
        retrieval_by_id=retrieval_by_id,
        findings_by_section=findings_by_section,
        recovery_promoted_ids=promoted_ids,
        compared_ids=set(coverage_update.get("compared_section_ids") or []),
    )
    merged_coverage["section_omit_reasons"] = omit_map
    boilerplate_hard = sum(
        1 for row in omit_map.values() if row.get("omit_reason") == "boilerplate_hard_skip"
    )
    boilerplate_soft = sum(
        1
        for row in omit_map.values()
        if row.get("omit_reason") == "boilerplate_soft_pending_counsel"
    )

    stats = dict(compliance_stats or {})
    stats["sections_compared_unique"] = int(coverage_update["compared_count"])
    nested = dict(stats.get("section_coverage") or {})
    stats["section_coverage"] = {**nested, **merged_coverage}
    stats["section_omit_reasons"] = omit_map
    stats["omit_boilerplate_hard_count"] = boilerplate_hard
    stats["omit_boilerplate_soft_counsel_count"] = boilerplate_soft

    updated_artifact = artifact.model_copy(
        update={
            "section_coverage": merged_coverage,
            "compliance_stats": stats,
        }
    )
    return updated_artifact, merged_coverage, stats


def _resolve_compared_and_omitted(
    *,
    report: ReviewReport,
    artifact: ReviewArtifact | None,
    stats: dict[str, Any],
    section_coverage: dict[str, Any],
    reviewable_count: int,
) -> tuple[int, list[str], list[str]]:
    """Resolve X and ID lists with presence-based authoritative keys (Phase D)."""
    compared_ids: list[str] | None = None
    omitted_ids: list[str] | None = None

    if "compared_section_ids" in section_coverage:
        parsed = _as_str_id_list(section_coverage.get("compared_section_ids"))
        if parsed is not None:
            compared_ids = parsed

    if "omitted_section_ids" in section_coverage:
        parsed_omit = _as_str_id_list(section_coverage.get("omitted_section_ids"))
        if parsed_omit is not None:
            omitted_ids = parsed_omit

    if compared_ids is not None:
        x = len(compared_ids)
        if omitted_ids is None and artifact is not None and artifact.sections:
            compared_set = set(compared_ids)
            omitted_ids = [
                str(row.section_id).strip()
                for row in artifact.sections
                if str(row.section_id or "").strip()
                and str(row.section_id).strip() not in compared_set
            ]
        return x, compared_ids, omitted_ids or []

    # Legacy: derive before stale unique so AC-style drift is corrected on re-render.
    if artifact is not None:
        compare_items = list(artifact.compare_items or [])
        findings = list(report.findings or [])
        if _can_derive_compared_ids(compare_items=compare_items, findings=findings):
            derived = list_sections_with_compare_findings(
                compare_items=compare_items,
                findings=findings,
            )
            derived_omit: list[str] = []
            if artifact.sections:
                compared_set = set(derived)
                derived_omit = [
                    str(row.section_id).strip()
                    for row in artifact.sections
                    if str(row.section_id or "").strip()
                    and str(row.section_id).strip() not in compared_set
                ]
            return len(derived), derived, derived_omit

    x = _int_val(stats, "sections_compared_unique")
    if not x:
        x = _int_val(section_coverage, "compared_count")
    if not x:
        x = _int_val(stats, "sections_with_policy")
    if not x:
        x = _int_val(stats, "compare_items")

    if omitted_ids is None and reviewable_count > 0 and x > 0 and x < reviewable_count:
        # Cannot invent IDs without a set — leave empty (no omit line).
        omitted_ids = []
    return x, [], omitted_ids or []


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
    if not summary.sections_reviewable:
        summary.sections_reviewable = _int_val(section_coverage, "reviewable_count")

    (
        summary.sections_compared,
        summary.compared_section_ids,
        summary.omitted_section_ids,
    ) = _resolve_compared_and_omitted(
        report=report,
        artifact=artifact,
        stats=stats,
        section_coverage=section_coverage,
        reviewable_count=summary.sections_reviewable,
    )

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
