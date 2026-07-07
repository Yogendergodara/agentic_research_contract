"""Per-section tag quality metrics for policy sync validation (IDX-ACCURACY)."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass

from document_core.schemas.taxonomy import BROAD_POLICY_CATEGORIES, normalize_categories


@dataclass(frozen=True)
class TagQualityMetrics:
    section_count: int
    tag_distribution: dict[str, int]
    broad_only_section_count: int
    broad_only_section_pct: float
    uniform_stamp: bool
    dominant_tag_signature: tuple[str, ...]
    dominant_signature_pct: float
    tagger_broad_fallback_count: int = 0


def _section_specific_tags(categories: list[str]) -> list[str]:
    norm = normalize_categories(categories)
    return [cat for cat in norm if cat not in BROAD_POLICY_CATEGORIES]


def compute_tag_quality_metrics(
    section_categories: list[list[str]],
    *,
    uniform_stamp_threshold: float = 0.80,
    min_sections_for_stamp: int = 3,
    tagger_broad_fallback_count: int = 0,
) -> TagQualityMetrics:
    """Score per-section tagging spread — catches union-level false passes."""
    signatures: list[tuple[str, ...]] = []
    tag_counter: Counter[str] = Counter()
    broad_only = 0

    for cats in section_categories:
        norm = normalize_categories(cats)
        signatures.append(tuple(sorted(norm)))
        for tag in norm:
            tag_counter[tag] += 1
        if norm and not _section_specific_tags(norm):
            broad_only += 1

    section_count = len(section_categories)
    broad_pct = (broad_only / section_count) if section_count else 0.0

    sig_counter = Counter(signatures)
    dominant_sig: tuple[str, ...] = ()
    dominant_pct = 0.0
    uniform_stamp = False
    if signatures:
        dominant_sig, dominant_count = sig_counter.most_common(1)[0]
        dominant_pct = dominant_count / len(signatures)
        uniform_stamp = (
            section_count >= min_sections_for_stamp
            and dominant_pct >= uniform_stamp_threshold
            and len(dominant_sig) > 0
        )

    return TagQualityMetrics(
        section_count=section_count,
        tag_distribution=dict(tag_counter.most_common(12)),
        broad_only_section_count=broad_only,
        broad_only_section_pct=round(broad_pct, 4),
        uniform_stamp=uniform_stamp,
        dominant_tag_signature=dominant_sig,
        dominant_signature_pct=round(dominant_pct, 4),
        tagger_broad_fallback_count=tagger_broad_fallback_count,
    )


def tag_quality_warnings(
    metrics: TagQualityMetrics,
    *,
    document_title: str,
    max_broad_only_section_pct: float = 0.35,
    min_sections_for_broad_ratio: int = 3,
    uniform_stamp_threshold: float = 0.80,
) -> list[str]:
    """Human-readable sync warnings from per-section metrics."""
    warnings: list[str] = []
    if (
        metrics.section_count >= min_sections_for_broad_ratio
        and metrics.broad_only_section_pct > max_broad_only_section_pct
    ):
        warnings.append(
            f"broad_only_sections:{metrics.broad_only_section_pct:.0%} "
            f"({metrics.broad_only_section_count}/{metrics.section_count} sections lack specific tags)"
        )
    if metrics.uniform_stamp and metrics.dominant_signature_pct >= uniform_stamp_threshold:
        tags = ", ".join(metrics.dominant_tag_signature) or "(empty)"
        warnings.append(
            f"over_stamp:{metrics.dominant_signature_pct:.0%} sections share tag set [{tags}]"
        )
    if metrics.tagger_broad_fallback_count > 0 and metrics.section_count >= min_sections_for_broad_ratio:
        ratio = metrics.tagger_broad_fallback_count / metrics.section_count
        if ratio >= 0.25:
            warnings.append(
                f"broad_fallback_heavy:{metrics.tagger_broad_fallback_count} sections "
                f"needed keyword reinfer ({ratio:.0%} of sections)"
            )
    _ = document_title
    return warnings
