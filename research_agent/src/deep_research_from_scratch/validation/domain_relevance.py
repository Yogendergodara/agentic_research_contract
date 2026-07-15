"""Domain relevance filter.

Drops sources that are clearly from the wrong legal domain relative to the
research brief. Example: a BNS criminal law source for a fintech/FEMA query.
"""

from __future__ import annotations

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
            "498a",
            "dowry",
        ],
    ),
    (
        "criminal_agency",
        [
            "cbi.gov.in",
            "nia.gov.in",
            "central bureau of investigation",
            "national investigation agency",
        ],
        [
            "criminal",
            "fir",
            "arrest",
            "prosecution",
            "cbi",
            "nia",
            "chargesheet",
            "police",
            "investigation agency",
        ],
    ),
    (
        "family_law",
        [
            "hindu marriage act",
            "special marriage act",
            "hindu succession act",
            "personal law",
            "guardians and wards",
            "domestic violence act",
            "protection of women from domestic violence",
            "visitation",
            "guardianship",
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
            "visitation",
            "guardianship",
            "grandparent",
            "live-in",
            "live in",
            "domestic violence",
            "hindu succession",
            "special marriage",
        ],
    ),
    (
        "contract_commercial",
        [
            "limitation of liability",
            "consequential damages",
            "indemnity clause",
            "saas agreement",
            "software license",
        ],
        [
            "contract",
            "liability",
            "damages",
            "saas",
            "limitation",
            "breach",
            "indemnity",
            "commercial",
        ],
    ),
    (
        "corporate_nclt",
        [
            "nclt",
            "companies act",
            "oppression and mismanagement",
            "section 213",
            "section 241",
            "sfio",
        ],
        [
            "nclt",
            "companies act",
            "corporate",
            "fraud",
            "investigation",
            "oppression",
            "mismanagement",
            "director",
            "shareholder",
            "governance",
            "section 213",
            "section 169",
        ],
    ),
    (
        "nbfc_finance",
        [
            "moneywise financial",
            "muthoot finance",
            "nbfc",
            "loan recovery",
            "internet and mobile association",
            "virtual digital asset",
        ],
        [
            "nbfc",
            "loan",
            "finance",
            "crypto",
            "recovery",
            "rbi",
            "muthoot",
            "moneywise",
            "virtual digital",
        ],
    ),
]


def _source_domain(source: RetrievedSource) -> str | None:
    """Return the domain label if the source title/url matches a cluster."""
    blob = f"{source.title or ''} {source.url or ''}".lower()
    for label, title_kws, _ in _DOMAIN_CLUSTERS:
        if any(kw in blob for kw in title_kws):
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
