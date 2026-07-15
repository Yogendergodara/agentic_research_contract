"""Cross-case contamination guard.

Removes sources that belong to a completely different case or entity from the one
being researched. Contaminated sources inflate citation counts without adding
relevant authority and can cause the writer to mix up facts across cases.
"""

from __future__ import annotations

from deep_research_from_scratch.source_registry import RetrievedSource
from deep_research_from_scratch.validation.models import ResolvedEntity


def case_scope_key(resolved: ResolvedEntity | None) -> str:
    """Return a normalised string key that identifies the research scope.

    Used to stamp the agent state so downstream nodes can quickly check
    whether a new source belongs to the same case.
    """
    if resolved is None:
        return ""
    parts = [resolved.entity] + list(resolved.aliases)
    return "|".join(p.lower().strip() for p in parts if p)


def _source_matches_scope(
    source: RetrievedSource,
    resolved: ResolvedEntity,
) -> bool:
    """True when the source plausibly belongs to the resolved entity's scope."""
    haystack = f"{source.title} {source.excerpt}".lower()
    terms = [resolved.entity] + list(resolved.aliases) + list(
        resolved.expanded_search_terms or []
    )
    return any(t and t.lower() in haystack for t in terms)


def filter_contaminated_sources(
    sources: list[RetrievedSource],
    resolved: ResolvedEntity | None,
    brief: str,
) -> tuple[list[RetrievedSource], int]:
    """Remove sources that do not belong to the research scope.

    When no entity is resolved (general legal question), no sources are dropped.

    Returns:
        clean           — sources that passed the contamination check.
        rejected_count  — number of sources dropped as contaminated.
    """
    if resolved is None:
        return sources, 0

    clean: list[RetrievedSource] = []
    rejected = 0

    for source in sources:
        if _source_matches_scope(source, resolved):
            clean.append(source)
        else:
            rejected += 1

    return clean, rejected
