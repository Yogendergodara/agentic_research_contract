"""Retrieval failure recovery — regenerate alternative search queries."""

from __future__ import annotations

from deep_research_from_scratch.config import config as app_config
from deep_research_from_scratch.domain_policy import (
    official_fallback_site_queries,
    primary_trusted_site_queries,
    trusted_site_query,
)
from deep_research_from_scratch.validation.models import ResolvedEntity


def build_recovery_queries(
    resolved: ResolvedEntity | None,
    brief: str = "",
    prior_queries: list[str] | None = None,
) -> list[str]:
    """Generate alternative search queries when alignment fails."""
    seen = {q.lower().strip() for q in (prior_queries or []) if q}
    candidates: list[str] = []

    def _add(q: str) -> None:
        q = q.strip()
        if q and q.lower() not in seen and len(q) >= 4:
            seen.add(q.lower())
            candidates.append(q)

    if resolved:
        _add(resolved.entity)
        for alias in resolved.aliases:
            _add(alias)
        for term in resolved.expanded_search_terms:
            _add(term)
            _add(trusted_site_query("indiankanoon.org", term))
        for landmark in resolved.landmark_candidates:
            _add(f"{resolved.entity} {landmark}")
            _add(trusted_site_query("indiankanoon.org", landmark))

    if brief:
        brief_seed = brief[:200]
        _add(brief_seed)
        for site_q in primary_trusted_site_queries(brief_seed, max_queries=3):
            _add(site_q)

    # Domain-specific expansions (trusted hosts only)
    if resolved and resolved.domain == "criminal":
        _add(trusted_site_query("indiankanoon.org", f"{resolved.entity} conviction judgment"))
        _add(trusted_site_query("indiankanoon.org", f"{resolved.entity} Supreme Court"))

    for site_q in official_fallback_site_queries(brief[:200] if brief else "", max_queries=2):
        _add(site_q)

    return candidates[:8]


def should_retry_retrieval(
    aligned_count: int,
    total_count: int,
    retries: int,
    resolved: ResolvedEntity | None,
) -> bool:
    if retries >= app_config.MAX_RETRIEVAL_RECOVERY_ROUNDS:
        return False
    if total_count == 0:
        return True
    if aligned_count == 0 and resolved is not None:
        return True
    if total_count > 0 and aligned_count / total_count < 0.3:
        return True
    return False
