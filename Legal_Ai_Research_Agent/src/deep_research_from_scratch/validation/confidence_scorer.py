"""Phase 9 — Confidence scoring engine."""

from __future__ import annotations

from deep_research_from_scratch.validation.models import (
    CitationCoverageReport,
    CoverageReport,
    ResearchQualityMetrics,
    SourceValidation,
    ValidatedClaim,
)
from deep_research_from_scratch.validation.consensus_engine import consensus_score


def compute_confidence(
    source_validations: list[SourceValidation],
    citation_report: CitationCoverageReport,
    coverage_report: CoverageReport,
    claims: list[ValidatedClaim],
    consensus_pct: float,
    *,
    entity_score: float = 0.0,
    alignment_score: float = 0.0,
    temporal_score: float = 0.0,
    verification_score: float = 0.0,
) -> ResearchQualityMetrics:
    """Compute overall confidence and sub-metrics."""
    total_claims = len(claims) or 1
    unsupported = sum(1 for c in claims if c.support_level == "unsupported")
    unsupported_pct = round(unsupported / total_claims * 100, 1)

    hallucination_rate = unsupported_pct  # aligned with unsupported claims

    if source_validations:
        source_quality = sum(v.trust_score for v in source_validations) / len(
            source_validations
        )
        relevance = sum(v.relevance_score for v in source_validations) / len(
            source_validations
        )
    else:
        source_quality = 50.0
        relevance = 50.0

    coverage_pct = coverage_report.coverage_pct
    citation_pct = citation_report.coverage_pct

    entity_component = entity_score if entity_score > 0 else 50.0
    alignment_component = alignment_score if alignment_score > 0 else relevance
    temporal_component = temporal_score if temporal_score > 0 else 70.0
    verification_component = verification_score if verification_score > 0 else (100 - unsupported_pct)

    overall = (
        0.15 * source_quality
        + 0.20 * citation_pct
        + 0.15 * consensus_pct
        + 0.10 * coverage_pct
        + 0.10 * (100 - unsupported_pct)
        + 0.10 * entity_component
        + 0.10 * alignment_component
        + 0.05 * temporal_component
        + 0.05 * verification_component
    )
    overall = round(max(0.0, min(100.0, overall)), 1)

    reasoning: list[str] = []
    if source_quality >= 70:
        reasoning.append(f"Source quality is strong ({source_quality:.0f}/100).")
    else:
        reasoning.append(f"Source quality is moderate ({source_quality:.0f}/100).")
    if entity_score > 0:
        reasoning.append(f"Entity resolution confidence: {entity_score:.0f}/100.")
    if alignment_score > 0:
        reasoning.append(f"Query-source alignment: {alignment_score:.0f}/100.")
    if temporal_score > 0:
        reasoning.append(f"Temporal law selection: {temporal_score:.0f}/100.")
    reasoning.append(
        f"{citation_report.supported_claims}/{citation_report.total_claims} claims have citation support."
    )
    if unsupported:
        reasoning.append(f"{unsupported} claim(s) lack sufficient evidence.")
    conflicting = sum(1 for c in claims if c.consensus == "conflicting")
    if conflicting:
        reasoning.append(f"{conflicting} claim(s) have conflicting source evidence.")

    return ResearchQualityMetrics(
        citation_coverage_pct=citation_pct,
        unsupported_claim_pct=unsupported_pct,
        hallucination_rate_pct=hallucination_rate,
        source_quality_score=round(source_quality, 1),
        relevance_score=round(relevance, 1),
        coverage_completeness_pct=coverage_pct,
        consensus_score=consensus_pct,
        entity_score=round(entity_component, 1),
        alignment_score=round(alignment_component, 1),
        temporal_score=round(temporal_component, 1),
        verification_score=round(verification_component, 1),
        overall_confidence_pct=overall,
        confidence_reasoning=reasoning,
        citation_report=citation_report,
        coverage_report=coverage_report,
    )
