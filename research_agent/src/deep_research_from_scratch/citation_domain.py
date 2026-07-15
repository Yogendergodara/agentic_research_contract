"""Citation-domain keyword extraction and source filtering for ToA isolation.

Citations must share at least one domain keyword with the CURRENT query, and
must not match known foreign-domain markers (NBFC/crypto loan cases, CBI/NIA
homepages on civil NCLT queries, etc.).
"""

from __future__ import annotations

import logging
import re
from typing import Any

from deep_research_from_scratch.source_registry import RetrievedSource

logger = logging.getLogger(__name__)

# Query → domain keywords (first matching group wins; keywords are additive
# across overlapping groups when multiple match).
_DOMAIN_GROUPS: list[tuple[re.Pattern[str], list[str]]] = [
    (
        re.compile(
            r"\b(saas|liability\s+cap|limitation\s+of\s+liability|consequential\s+damages|"
            r"contract(?:ual)?|breach|damages|indemnit|software\s+as\s+a\s+service)\b",
            re.IGNORECASE,
        ),
        ["contract", "liability", "damages", "limitation", "breach", "saas", "indemnity"],
    ),
    (
        re.compile(
            r"\b(grandparent|visitation|custody|guardianship|child\s+welfare|"
            r"live-?in|maintenance|matrimonial|divorce|family\s+court|"
            r"special\s+marriage|hindu\s+succession)\b",
            re.IGNORECASE,
        ),
        [
            "custody",
            "visitation",
            "guardianship",
            "family",
            "child",
            "welfare",
            "maintenance",
            "marriage",
            "guardians and wards",
            "domestic violence",
        ],
    ),
    (
        re.compile(
            r"\b(nclt|companies\s+act|investigate.*affairs|section\s+213|"
            r"oppression|mismanagement|corporate\s+governance|sfio)\b",
            re.IGNORECASE,
        ),
        [
            "companies act",
            "nclt",
            "fraud",
            "investigation",
            "corporate",
            "governance",
            "section 213",
            "oppression",
        ],
    ),
    (
        re.compile(r"\b(maternity|pregnant|pregnancy\s+leave)\b", re.IGNORECASE),
        ["maternity", "employee", "employment", "dismissal", "benefit", "leave"],
    ),
    (
        re.compile(
            r"\b(esop|unvested|change\s+of\s+control|share\s+purchase|sweat\s+equity)\b",
            re.IGNORECASE,
        ),
        ["esop", "vest", "share", "equity", "acquisition", "control", "employee stock"],
    ),
    (
        re.compile(
            r"\b(whistleblower|vigil\s+mechanism|inflating\s+revenue|accounting\s+fraud|"
            r"cfo)\b",
            re.IGNORECASE,
        ),
        [
            "whistleblower",
            "vigil",
            "auditor",
            "fraud",
            "companies act",
            "lodr",
            "section 143",
            "section 177",
        ],
    ),
    (
        re.compile(r"\b(llp|limited\s+liability\s+partnership|convert.*company)\b", re.IGNORECASE),
        ["llp", "conversion", "partnership", "schedule", "company", "shareholder"],
    ),
    (
        re.compile(
            r"\b(arbitration|arbitral|patent\s+illegality|section\s+34)\b",
            re.IGNORECASE,
        ),
        ["arbitration", "arbitral", "award", "conciliation", "section 34"],
    ),
    (
        re.compile(
            r"\b(nbfc|loan\s+recovery|muthoot|moneywise|crypto|virtual\s+digital\s+asset)\b",
            re.IGNORECASE,
        ),
        ["nbfc", "loan", "finance", "crypto", "recovery", "rbi"],
    ),
    (
        re.compile(
            r"\b(court\s*-?\s*fee|court-fees|plaint\s+valuation|stamp\s+duty|"
            r"delhi\s+court\s+fee)\b",
            re.IGNORECASE,
        ),
        [
            "court fee",
            "court-fees",
            "court fees",
            "stamp",
            "plaint",
            "valuation",
            "delhi court fee",
        ],
    ),
    (
        re.compile(
            r"\b(adjournment|video\s*-?\s*conferenc|witness\s+examination|"
            r"guarantor|parent\s+guarantee|moratorium|liquidated\s+damages)\b",
            re.IGNORECASE,
        ),
        [
            "adjournment",
            "video",
            "conferencing",
            "witness",
            "guarantor",
            "guarantee",
            "moratorium",
            "liquidated damages",
            "section 74",
        ],
    ),
]

# Foreign-domain markers: drop when the query is NOT in the allowed domains.
_FOREIGN_MARKERS: list[tuple[tuple[str, ...], frozenset[str]]] = [
    # (markers in source text/url, query domains that MAY keep them)
    (
        ("moneywise financial", "aps associated", "muthoot finance", "internet and mobile association"),
        frozenset({"nbfc", "loan", "finance", "crypto", "recovery", "rbi", "arbitration"}),
    ),
    (
        ("cbi.gov.in", "nia.gov.in", "central bureau of investigation", "national investigation agency"),
        frozenset({"criminal", "fir", "arrest", "prosecution", "cbi", "nia"}),
    ),
    (
        (
            "court-fees act",
            "court fees act",
            "delhi court fee",
            "delhi court-fees",
            "court fee amendment act 2012",
            "court fees amendment",
        ),
        frozenset(
            {
                "court fee",
                "court-fees",
                "court fees",
                "stamp",
                "plaint",
                "valuation",
                "delhi court fee",
            }
        ),
    ),
]

_GENERIC_STOP = frozenset(
    {
        "the", "and", "for", "with", "from", "that", "this", "what", "when", "will",
        "our", "are", "is", "to", "of", "a", "an", "in", "on", "at", "by", "or",
        "we", "can", "has", "have", "was", "be", "as", "if", "not", "about",
    }
)


def extract_citation_domain_keywords(query: str) -> list[str]:
    """Extract 3–8 domain keywords from the current query only."""
    text = query or ""
    found: list[str] = []
    seen: set[str] = set()
    for pattern, keywords in _DOMAIN_GROUPS:
        if pattern.search(text):
            for kw in keywords:
                key = kw.lower()
                if key not in seen:
                    seen.add(key)
                    found.append(kw)
    if found:
        return found[:8]

    # Fallback: significant content tokens from the query
    tokens = [
        t.lower()
        for t in re.findall(r"[A-Za-z][A-Za-z0-9\-]{2,}", text)
        if t.lower() not in _GENERIC_STOP
    ]
    for t in tokens:
        if t not in seen:
            seen.add(t)
            found.append(t)
        if len(found) >= 6:
            break
    return found


def _source_blob(src: RetrievedSource | dict[str, Any]) -> str:
    if isinstance(src, dict):
        parts = [
            str(src.get("title") or ""),
            str(src.get("url") or ""),
            str(src.get("excerpt") or src.get("snippet") or ""),
            str(src.get("citation") or ""),
        ]
    else:
        parts = [
            src.title or "",
            src.url or "",
            src.excerpt or "",
            src.citation or "",
        ]
    return " ".join(parts).lower()


def _shares_domain_keywords(blob: str, domain_keywords: list[str]) -> bool:
    if not domain_keywords:
        return True
    return any(kw.lower() in blob for kw in domain_keywords)


def _is_foreign_domain_source(blob: str, domain_keywords: list[str]) -> bool:
    """True when source matches a known contaminant marker outside allowed domains."""
    domain_set = {k.lower() for k in domain_keywords}
    for markers, allowed in _FOREIGN_MARKERS:
        if any(m in blob for m in markers):
            if domain_set.isdisjoint(allowed):
                return True
    return False


def source_passes_citation_domain(
    query: str,
    source: RetrievedSource | dict[str, Any],
    *,
    domain_keywords: list[str] | None = None,
    require_keyword_overlap: bool | None = None,
) -> bool:
    """True when a source is eligible for citation/ToA for this query.

    Always drops known foreign-domain markers when the query domain does not
    allow them. When domain keywords exist, require keyword overlap by default.
    """
    keywords = domain_keywords if domain_keywords is not None else extract_citation_domain_keywords(query)
    if require_keyword_overlap is None:
        require_keyword_overlap = bool(keywords)
    blob = _source_blob(source)
    if _is_foreign_domain_source(blob, keywords):
        return False
    if require_keyword_overlap and keywords and blob.strip():
        if not _shares_domain_keywords(blob, keywords):
            return False
    return True


def filter_sources_by_citation_domain(
    query: str,
    sources: list[RetrievedSource],
    *,
    require_keyword_overlap: bool | None = None,
) -> list[RetrievedSource]:
    """Drop domain-mismatched sources from the citation/ToA pool.

    When the query yields domain keywords, keyword overlap is required by default
    (soft pass only when no keywords were extracted).
    """
    if not sources:
        return []
    keywords = extract_citation_domain_keywords(query)
    if require_keyword_overlap is None:
        require_keyword_overlap = bool(keywords)
    kept: list[RetrievedSource] = []
    dropped = 0
    for src in sources:
        if source_passes_citation_domain(
            query,
            src,
            domain_keywords=keywords,
            require_keyword_overlap=require_keyword_overlap,
        ):
            kept.append(src)
        else:
            dropped += 1
            logger.info(
                "citation_domain_drop title=%r query_kw=%s",
                (src.title or "")[:80],
                keywords[:5],
            )
    if dropped:
        logger.info(
            "citation_domain_filter kept=%d dropped=%d keywords=%s",
            len(kept),
            dropped,
            keywords,
        )
    return kept


def response_has_domain_mismatched_citations(query: str, response: str) -> bool:
    """True when known contaminant case/agency names appear in a wrong-domain answer."""
    response_lower = (response or "").lower()
    keywords = extract_citation_domain_keywords(query)
    domain_set = {k.lower() for k in keywords}
    for markers, allowed in _FOREIGN_MARKERS:
        if domain_set.isdisjoint(allowed):
            for m in markers:
                if m in response_lower:
                    logger.critical(
                        "CITATION_DOMAIN_MISMATCH: '%s' in response for query domain %s",
                        m,
                        keywords[:5],
                    )
                    return True
    return False
