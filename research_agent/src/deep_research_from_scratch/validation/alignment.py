"""Query-source entity alignment validation.

Checks whether a retrieved source is actually about the entity/topic the user
asked about, rather than a tangentially related or entirely different case.
"""

from __future__ import annotations

from deep_research_from_scratch.source_registry import RetrievedSource
from deep_research_from_scratch.validation.models import AlignmentResult, ResolvedEntity

# A source is considered aligned when its score meets this threshold.
_ALIGNED_THRESHOLD = 40


def score_alignment(
    resolved: ResolvedEntity | None,
    source: RetrievedSource,
) -> AlignmentResult:
    """Score how well *source* aligns with the resolved research entity.

    When no entity is resolved (general legal question without a specific named
    entity), every source passes alignment so the pipeline is not blocked.
    """
    if resolved is None:
        return AlignmentResult(
            source_url=source.url,
            query_entity="",
            alignment_score=100,
            aligned=True,
            reason="No entity constraint — source passes alignment by default",
        )

    haystack = f"{source.title} {source.excerpt}".lower()

    # Build the full term list: primary entity + aliases + expanded search terms
    terms: list[str] = [resolved.entity] + list(resolved.aliases) + list(
        resolved.expanded_search_terms or []
    )
    matched = [t for t in terms if t and t.lower() in haystack]

    if matched:
        score = 90
        reason = f"Matched: {', '.join(matched[:3])}"
        retrieved_entity = matched[0]
    else:
        score = 10
        reason = f"No match for '{resolved.entity}' or its aliases in source title/excerpt"
        retrieved_entity = ""

    return AlignmentResult(
        source_url=source.url,
        query_entity=resolved.entity,
        retrieved_entity=retrieved_entity,
        alignment_score=score,
        aligned=score >= _ALIGNED_THRESHOLD,
        reason=reason,
    )


def filter_aligned_sources(
    sources: list[RetrievedSource],
    resolved: ResolvedEntity | None,
    brief: str,
) -> tuple[list[RetrievedSource], list[AlignmentResult], int]:
    """Filter *sources* to those aligned with the resolved entity.

    Returns:
        kept            — sources that passed alignment.
        alignment_results — AlignmentResult for every source (kept + rejected).
        rejected_count  — number of sources that failed alignment.
    """
    kept: list[RetrievedSource] = []
    results: list[AlignmentResult] = []
    rejected = 0

    for source in sources:
        result = score_alignment(resolved, source)
        results.append(result)
        if result.aligned:
            kept.append(source)
        else:
            rejected += 1

    return kept, results, rejected


def average_alignment(alignment_results: list[AlignmentResult]) -> float:
    """Return the mean alignment score across all results (0–100).

    Returns 100.0 when the list is empty (no filtering applied).
    """
    if not alignment_results:
        return 100.0
    return sum(r.alignment_score for r in alignment_results) / len(alignment_results)
