"""Domain relevance filter.

Drops sources that are clearly from the wrong legal domain relative to the
research brief. Example: a BNS criminal law source for a fintech/FEMA query.
"""

from __future__ import annotations

import re

from deep_research_from_scratch.source_registry import RetrievedSource

# Domain keyword clusters: (domain_label, title_keywords, brief_exclusion_keywords)
# A source is dropped if its title matches a domain cluster AND the brief contains
# none of the cluster's keywords.
_DOMAIN_CLUSTERS: list[tuple[str, list[str], list[str]]] = [
    (
        "criminal_general",
        [
            "bharatiya nyaya sanhita",
            "bns",
            "bharatiya nagarik suraksha sanhita",
            "bnss",
            "bharatiya sakshya adhiniyam",
            "bsa",
            "indian penal code",
            "ipc",
            "code of criminal procedure",
            "crpc",
        ],
        [
            "criminal",
            "offence",
            "accused",
            "bail",
            "chargesheet",
            "cheque bounce",
            "section 138",
            "dishonour",
            "prosecution",
            "fir",
            "arrest",
            "conviction",
            "murder",
            "robbery",
            "theft",
            "assault",
        ],
    ),
    (
        "family_law",
        [
            "hindu marriage act",
            "special marriage act",
            "hindu succession act",
            "personal law",
        ],
        [
            "divorce",
            "matrimonial",
            "succession",
            "inheritance",
            "marriage",
            "custody",
            "maintenance",
            "alimony",
            "family",
        ],
    ),
]


def _source_domain(source: RetrievedSource) -> str | None:
    """Return the domain label if the source title matches a cluster."""
    title = (source.title or "").lower()
    for label, title_kws, _ in _DOMAIN_CLUSTERS:
        if any(kw in title for kw in title_kws):
            return label
    return None


def _brief_covers_domain(brief: str, domain_label: str) -> bool:
    """True when the research brief contains any keyword for this domain."""
    brief_lower = brief.lower()
    for label, _, brief_kws in _DOMAIN_CLUSTERS:
        if label == domain_label:
            return any(kw in brief_lower for kw in brief_kws)
    return True


def filter_domain_irrelevant_sources(
    sources: list[RetrievedSource],
    brief: str,
) -> tuple[list[RetrievedSource], int]:
    """Remove sources from a legal domain unrelated to the research brief.

    Returns:
        clean           — sources kept as domain-relevant.
        dropped_count   — number of sources removed.
    """
    clean: list[RetrievedSource] = []
    dropped = 0

    for source in sources:
        domain = _source_domain(source)
        if domain is None:
            clean.append(source)
            continue
        if _brief_covers_domain(brief, domain):
            clean.append(source)
        else:
            dropped += 1

    return clean, dropped
