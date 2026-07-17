"""Validation pipeline orchestrator for graph nodes."""

from __future__ import annotations

import re
from typing import Any

from research_agent.config import config as app_config
from research_agent.source_registry import (
    RetrievedSource,
    assign_source_indices,
    build_verification_corpus,
    filter_citable_sources,
    rank_sources_by_authority,
)
from research_agent.validation.claim_validation import validate_claims
from research_agent.validation.citation_verification import verify_citations
from research_agent.validation.confidence_scorer import compute_confidence
from research_agent.validation.consensus_engine import apply_consensus, consensus_score
from research_agent.validation.coverage_checker import build_gap_queries, check_coverage
from research_agent.validation.evidence_extraction import extract_evidence, format_evidence_pack
from research_agent.validation.gap_detection import detect_research_gaps
from research_agent.validation.hallucination_detector import detect_hallucinations
from research_agent.validation.metrics import record_metrics_snapshot
from research_agent.validation.models import (
    LEGACY_REPORT_SECTIONS,
    REQUIRED_REPORT_SECTIONS,
    ResearchQualityMetrics,
    SourceValidation,
)
from research_agent.validation.source_validation import validate_sources
from research_agent.validation.statement_classification import classify_all_claims


def _collect_sources(state: dict[str, Any]) -> list[RetrievedSource]:
    """Turn-only sources by default; session pool only for explicit FOLLOW_UP briefs.

    Falling back to session ``retrieved_sources`` on non-follow-up turns is the
    primary sticky-citation path (Court-Fees / Limitation / RBI reuse).
    """
    brief = (state.get("research_brief") or "").upper()
    explicit_follow_up = "TURN_TYPE: FOLLOW_UP" in brief
    if state.get("isolate_turn") or not explicit_follow_up:
        raw = state.get("turn_retrieved_sources") or []
    else:
        raw = state.get("turn_retrieved_sources") or state.get("retrieved_sources") or []
    sources: list[RetrievedSource] = []
    for item in raw:
        sources.append(
            item if isinstance(item, RetrievedSource) else RetrievedSource(**item)
        )
    return sources


def run_pre_write_validation(
    state: dict[str, Any],
    *,
    rank_sources: bool = False,
) -> dict:
    """Phases 1, 4, 6 — validate sources, filter, check coverage.

    When ``rank_sources`` is True (deep research only), sources are first ordered by
    authority + legal significance + recency. Applies alignment and contamination
    guards when production layers are enabled.
    """
    from research_agent.validation.alignment import filter_aligned_sources
    from research_agent.validation.contamination import filter_contaminated_sources
    from research_agent.validation.domain_relevance import (
        filter_domain_irrelevant_sources,
    )

    brief = state.get("research_brief") or ""
    collected = _collect_sources(state)
    resolved = state.get("resolved_entity")

    if app_config.ENABLE_ENTITY_RESOLUTION and collected:
        collected, _, _ = filter_aligned_sources(collected, resolved, brief)
    if app_config.ENABLE_CONTAMINATION_GUARD and collected:
        collected, _ = filter_contaminated_sources(collected, resolved, brief)
        collected, _ = filter_domain_irrelevant_sources(collected, brief)

    if rank_sources:
        if app_config.USE_AUTHORITY_HIERARCHY_RANKING:
            from research_agent.authority_hierarchy import (
                rank_sources_by_authority as rank_by_hierarchy,
            )

            collected = rank_by_hierarchy(collected, verified_only=False)
        else:
            collected = rank_sources_by_authority(collected, resolved_entity=resolved)
    sources = assign_source_indices(collected)
    notes = state.get("notes") or []

    validated_pairs = validate_sources(sources, brief)
    updated_sources = [src for src, _ in validated_pairs]
    validations = [val for _, val in validated_pairs]

    citable = filter_citable_sources(updated_sources)
    required_dims = state.get("research_coverage_targets") or None
    coverage = check_coverage(
        brief, citable, notes,
        required_dimensions=required_dims,
        research_type=str(state.get("research_type") or ""),
    )
    gap_queries = build_gap_queries(coverage, brief)

    metrics = state.get("research_metrics") or ResearchQualityMetrics(coverage_report=coverage)
    if not isinstance(metrics, ResearchQualityMetrics):
        metrics = ResearchQualityMetrics(coverage_report=coverage)
    else:
        metrics = metrics.model_copy(update={"coverage_report": coverage})
    if resolved:
        metrics.entity_score = resolved.confidence
    if state.get("research_type"):
        metrics.research_type = str(state.get("research_type"))
        metrics.research_type_confidence = float(
            state.get("research_type_confidence") or 0.0
        )

    return {
        "retrieved_sources": updated_sources,
        "source_validations": validations,
        "coverage_gap_queries": gap_queries,
        "research_metrics": metrics,
    }


def extract_evidence_node(state: dict[str, Any]) -> dict:
    """Build evidence pack from validated citable sources."""
    sources = filter_citable_sources(_collect_sources(state))
    snippets = extract_evidence(sources)
    return {"evidence_pack": snippets}


def format_evidence_for_state(state: dict[str, Any]) -> str:
    """Format evidence pack text for writer prompt."""
    snippets = state.get("evidence_pack") or []
    return format_evidence_pack(snippets)


def check_required_sections(report: str) -> list[str]:
    """Return missing required sections (supports new + legacy schemas)."""
    report_low = (report or "").lower()
    missing_new = [s for s in REQUIRED_REPORT_SECTIONS if s.lower() not in report_low]
    if not missing_new:
        return []
    legacy_hits = sum(1 for s in LEGACY_REPORT_SECTIONS if s.lower() in report_low)
    if legacy_hits >= 5 and "disclaimer" in report_low:
        return []
    return missing_new


def run_post_write_validation(
    state: dict[str, Any],
    det: dict | None = None,
):
    """Phases 2-10 — full post-generation validation pipeline."""
    from research_agent.state_scope import VerificationResult
    report = state.get("final_report") or ""
    notes = state.get("notes") or []
    raw_notes = state.get("raw_notes") or []
    brief = state.get("research_brief") or ""
    sources = filter_citable_sources(_collect_sources(state))
    validations = state.get("source_validations") or []

    findings = build_verification_corpus(notes, raw_notes, sources)

    claims = validate_claims(report, notes, raw_notes, sources)
    primary_ids = {
        s.source_index
        for s in sources
        if s.authority_tier == "primary" and s.source_index
    }
    claims = classify_all_claims(claims, primary_ids)
    claims = apply_consensus(claims)

    citation_report = verify_citations(report, findings, sources, claims)
    required_dims = state.get("research_coverage_targets") or None
    coverage = check_coverage(
        brief, sources, notes,
        required_dimensions=required_dims,
        research_type=str(state.get("research_type") or ""),
    )
    hallucination = detect_hallucinations(report, claims)
    cons_score = consensus_score(claims)

    metrics = compute_confidence(
        validations,
        citation_report,
        coverage,
        claims,
        cons_score,
        entity_score=float(getattr(state.get("resolved_entity"), "confidence", 0) or 0)
        if state.get("resolved_entity")
        else 0.0,
        alignment_score=float(
            getattr(state.get("research_metrics"), "alignment_score", 0) or 0
        )
        if state.get("research_metrics")
        else 0.0,
        temporal_score=float(
            getattr(state.get("applicable_laws"), "confidence", 0) or 0
        )
        if state.get("applicable_laws")
        else 0.0,
        verification_score=citation_report.coverage_pct,
    )
    metrics.hallucination_report = hallucination
    if state.get("research_type"):
        metrics.research_type = str(state.get("research_type"))
        metrics.research_type_confidence = float(
            state.get("research_type_confidence") or 0.0
        )
    metrics.research_gaps = detect_research_gaps(
        brief, coverage, claims, sources, findings, report
    )

    unsupported = [c.claim for c in claims if c.support_level == "unsupported"]
    missing_sections = check_required_sections(report)
    if det:
        missing_sections = det.get("missing_sections", missing_sections)

    passed = (
        citation_report.coverage_pct >= app_config.MIN_CITATION_COVERAGE_PCT
        and len(unsupported) == 0
        and not missing_sections
        and (det["passed"] if det else True)
    )

    required_fixes_parts = []
    if unsupported:
        required_fixes_parts.append(
            "Remove or mark as UNCERTAIN these unsupported claims: "
            + "; ".join(unsupported[:5])
        )
    if missing_sections:
        required_fixes_parts.append(
            "Add missing sections: " + ", ".join(missing_sections)
        )
    if metrics.research_gaps:
        required_fixes_parts.append(
            "Address research gaps: " + "; ".join(metrics.research_gaps[:3])
        )

    confidence_label = (
        "high"
        if metrics.overall_confidence_pct >= 75
        else "medium"
        if metrics.overall_confidence_pct >= 50
        else "low"
    )

    verification = VerificationResult(
        passed=passed,
        confidence=confidence_label,
        unsupported_claims=unsupported,
        missing_sections=missing_sections,
        required_fixes="\n".join(f"- {p}" for p in required_fixes_parts),
        overall_assessment=(
            f"Overall confidence {metrics.overall_confidence_pct}%. "
            f"Citation coverage {citation_report.coverage_pct}%."
        ),
        metrics=metrics,
    )

    return claims, metrics, verification


def sanitize_report(
    report: str,
    claims: list,
    metrics: ResearchQualityMetrics,
    verification: Any = None,
) -> str:
    """Remove unsupported claims from the user-facing report.

    Unsupported claims are deleted outright rather than flagged: the user does
    not want "[UNCERTAIN: ...]" (or any other) badge surfaced in the memo. Any
    whitespace/blank lines left by the removal are tidied up.
    """
    sanitized = report or ""

    for claim in claims:
        if claim.support_level == "unsupported" and claim.claim in sanitized:
            sanitized = sanitized.replace(claim.claim, "")

    # Tidy whitespace and blank lines left behind by removed claims.
    sanitized = re.sub(r"[ \t]{2,}", " ", sanitized)
    sanitized = re.sub(r"\n{3,}", "\n\n", sanitized)

    # NOTE: Confidence Assessment, Research Gaps, and Verification Summary
    # sections are intentionally NOT appended to the user-facing report.
    # The metrics are still computed and persisted for audit/logging via
    # record_metrics_snapshot, but never surfaced in the delivered memo.

    return sanitized


def route_after_coverage(state: dict[str, Any]) -> str:
    """Decide whether to run gap research or proceed to evidence extraction."""
    metrics = state.get("research_metrics")
    retries = state.get("gap_research_retries", 0)
    gap_queries = state.get("coverage_gap_queries") or []

    if (
        gap_queries
        and retries < app_config.MAX_GAP_RESEARCH_ROUNDS
        and metrics
        and metrics.coverage_report.coverage_pct < app_config.MIN_COVERAGE_SCORE
    ):
        return "targeted_gap_research"
    return "extract_evidence"
