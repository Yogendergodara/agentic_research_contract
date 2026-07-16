"""Trusted / restricted / official-fallback domain policy for legal retrieval.

Keep in sync with
research_agent/src/deep_research_from_scratch/domain_policy.py
"""

from __future__ import annotations

import os
import re
from typing import Literal
from urllib.parse import urlparse

PolicyTier = Literal["trusted", "official", "restricted", "other"]

TIER0_OFFICIAL_DOMAINS: tuple[tuple[str, str], ...] = (
    ("indiankanoon.org", "indiankanoon"),
    ("indiacode.nic.in", "indiacode"),
    ("digiscr.sci.gov.in", "escr"),
    ("sci.gov.in", "supremecourt"),
    ("main.sci.gov.in", "supremecourt"),
)

TIER1_TRUSTED_PUBLISHER_DOMAINS: tuple[tuple[str, str], ...] = (
    ("barandbench.com", "barandbench"),
    ("livelaw.in", "livelaw"),
    ("livelawbiz.com", "livelawbiz"),
    ("verdictum.in", "verdictum"),
    ("lawbeat.in", "lawbeat"),
    ("casemine.com", "casemine"),
    ("aironline.in", "aironline"),
    ("legal.economictimes.indiatimes.com", "legal_et"),
)

TIER2_TRUSTED_DATABASE_DOMAINS: tuple[tuple[str, str], ...] = (
    ("manupatra.com", "manupatra"),
    ("manupatra.ai", "manupatra_ai"),
    ("scconline.com", "scconline"),
    ("legal.thomsonreuters.com", "thomsonreuters"),
)

OFFICIAL_FALLBACK_HC_DOMAINS: tuple[tuple[str, str], ...] = (
    ("delhihighcourt.nic.in", "delhi_hc"),
    ("bombayhighcourt.nic.in", "bombay_hc"),
    ("calcuttahighcourt.gov.in", "calcutta_hc"),
    ("allahabadhighcourt.gov.in", "allahabad_hc"),
    ("hcmadras.tn.gov.in", "madras_hc"),
    ("karnatakajudiciary.kar.nic.in", "karnataka_hc"),
    ("highcourtofap.gov.in", "ap_hc"),
    ("uttarakhandhighcourt.gov.in", "uttarakhand_hc"),
    ("patnahighcourt.gov.in", "patna_hc"),
    ("hcraj.nic.in", "rajasthan_hc"),
    ("ghconline.gov.in", "gujarat_hc"),
    ("mphc.gov.in", "mp_hc"),
    ("punjabandharyana.nic.in", "punjab_hc"),
    ("orissahighcourt.nic.in", "orissa_hc"),
    ("kerhc.gov.in", "kerala_hc"),
    ("hcmis.gov.in", "hcmis"),
)

_OFFICIAL_FALLBACK_SUFFIXES = (".gov.in", ".nic.in")

# Statutory regulators whose sites don't match the official suffixes above
# (RBI is on .org.in) but publish authoritative rates, circulars, and
# notifications that legal queries routinely need. Also searched directly
# (see legal_authority_search.py's escalation ladder), not just used to
# filter generic web hits.
TIER2_REGULATOR_DOMAINS: tuple[tuple[str, str], ...] = (
    ("rbi.org.in", "rbi"),
    ("prsindia.org", "prsindia"),
    ("egazette.gov.in", "egazette"),
)
_TRUSTED_REGULATOR_DOMAINS = frozenset(host for host, _ in TIER2_REGULATOR_DOMAINS)

_TRUSTED_NEWS_DOMAINS = frozenset(
    {
        "barandbench.com",
        "livelaw.in",
        "livelawbiz.com",
        "verdictum.in",
        "lawbeat.in",
        "casemine.com",
        "aironline.in",
        "legal.economictimes.indiatimes.com",
    }
)

_TRUSTED_PAYWALL_DOMAINS = frozenset(
    {
        "manupatra.com",
        "manupatra.ai",
        "manupatrafast.com",
        "scconline.com",
        "legal.thomsonreuters.com",
    }
)

_BASE_TRUSTED_DOMAINS = (
    frozenset(
        host
        for tier in (
            TIER0_OFFICIAL_DOMAINS,
            TIER1_TRUSTED_PUBLISHER_DOMAINS,
            TIER2_TRUSTED_DATABASE_DOMAINS,
            OFFICIAL_FALLBACK_HC_DOMAINS,
        )
        for host, _ in tier
    )
    | _TRUSTED_REGULATOR_DOMAINS
)

_BASE_RESTRICTED_DOMAINS = frozenset(
    {
        "reddit.com",
        "redd.it",
        "quora.com",
        "instagram.com",
        "facebook.com",
        "fb.com",
        "linkedin.com",
        "twitter.com",
        "x.com",
        "tiktok.com",
        "threads.net",
        "pinterest.com",
        "lawrato.com",
        "justdial.com",
        "lawyersclubindia.com",
        "pathlegal.com",
        "legalserviceindia.com",
        "lawyersnjurists.com",
        "advocatekhoj.com",
        "wikipedia.org",
        "lawsikho.com",
        "ipleaders.in",
        "clearias.com",
        "medium.com",
    }
)

TRUSTED_PAYWALL_DOMAINS: frozenset[str] = _TRUSTED_PAYWALL_DOMAINS

_UNTRUSTED_PAYWALL_DOMAINS = frozenset(
    {
        "jstor.org",
        "heinonline.org",
        "westlaw.com",
        "lexisnexis.com",
        "vlex.com",
    }
)


def _parse_extra_domains(env_name: str) -> frozenset[str]:
    raw = os.environ.get(env_name, "")
    if not raw.strip():
        return frozenset()
    return frozenset(d.strip().lower() for d in raw.split(",") if d.strip())


TRUSTED_DOMAINS: frozenset[str] = _BASE_TRUSTED_DOMAINS | _parse_extra_domains(
    "TRUSTED_DOMAINS_EXTRA"
)
RESTRICTED_DOMAINS: frozenset[str] = _BASE_RESTRICTED_DOMAINS | _parse_extra_domains(
    "RESTRICTED_DOMAINS_EXTRA"
)


def normalize_host(url: str) -> str:
    host = urlparse(url or "").netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    return host


def _host_matches_domain(host: str, domain: str) -> bool:
    domain = domain.lower().lstrip(".")
    return host == domain or host.endswith(f".{domain}")


def is_restricted_domain(url: str) -> bool:
    host = normalize_host(url)
    if not host:
        return False
    if any(_host_matches_domain(host, d) for d in RESTRICTED_DOMAINS):
        return True
    if "blog." in host and not is_trusted_domain(url):
        return True
    return False


def is_trusted_domain(url: str) -> bool:
    host = normalize_host(url)
    if not host:
        return False
    return any(_host_matches_domain(host, d) for d in TRUSTED_DOMAINS)


def is_trusted_paywall_domain(url: str) -> bool:
    host = normalize_host(url)
    return any(_host_matches_domain(host, d) for d in TRUSTED_PAYWALL_DOMAINS)


def is_untrusted_paywall_domain(url: str) -> bool:
    host = normalize_host(url)
    return any(_host_matches_domain(host, d) for d in _UNTRUSTED_PAYWALL_DOMAINS)


def is_official_fallback_domain(url: str) -> bool:
    if is_restricted_domain(url):
        return False
    if is_trusted_domain(url):
        return True
    host = normalize_host(url)
    if not host:
        return False
    return any(host.endswith(suffix) or suffix.lstrip(".") in host for suffix in _OFFICIAL_FALLBACK_SUFFIXES)


def is_trusted_news_domain(url: str) -> bool:
    host = normalize_host(url)
    return any(_host_matches_domain(host, d) for d in _TRUSTED_NEWS_DOMAINS)


def domain_policy_tier(url: str) -> PolicyTier:
    if is_restricted_domain(url):
        return "restricted"
    if is_trusted_domain(url):
        return "trusted"
    if is_official_fallback_domain(url):
        return "official"
    return "other"


def policy_rank_priority(url: str) -> int:
    tier = domain_policy_tier(url)
    return {"trusted": 3, "official": 2, "other": 1, "restricted": 0}[tier]


def trusted_site_query(domain: str, query: str) -> str:
    return f"site:{domain} {query}".strip()


def primary_trusted_site_queries(query: str, *, max_queries: int = 6) -> list[str]:
    priority_hosts = [
        "indiankanoon.org",
        "indiacode.nic.in",
        "livelaw.in",
        "barandbench.com",
        "verdictum.in",
        "sci.gov.in",
    ]
    seen: set[str] = set()
    out: list[str] = []
    for host in priority_hosts:
        if host not in TRUSTED_DOMAINS:
            continue
        q = trusted_site_query(host, query)
        key = q.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(q)
        if len(out) >= max_queries:
            break
    return out


def official_fallback_site_queries(query: str, *, max_queries: int = 4) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for host, _ in OFFICIAL_FALLBACK_HC_DOMAINS:
        if host in {"indiankanoon.org", "indiacode.nic.in"}:
            continue
        q = trusted_site_query(host, query)
        key = q.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(q)
        if len(out) >= max_queries:
            break
    return out


_TOA_URL_PATTERNS = (
    r"contact[-\s]?us",
    r"supremecourtofindia\.nic\.in/contact",
    r"sci\.gov\.in.*contact",
    r"\.gov\.uk/",
    r"supremecourt\.gov",
    r"law\.cornell\.edu",
    r"findlaw\.com",
)
_TOA_URL_RE = re.compile("|".join(_TOA_URL_PATTERNS), re.IGNORECASE)
_TOA_TITLE_RE = re.compile(
    r"(contact\s+us|wikipedia|lawrato|justdial|supreme\s+court\s+of\s+india\s*[-–]?\s*wikipedia)",
    re.IGNORECASE,
)


def is_table_of_authorities_exclusion(url: str, title: str = "") -> bool:
    """Sources that must never appear in citations or ToA."""
    if is_restricted_domain(url):
        return True
    lower_url = (url or "").lower()
    if not lower_url.startswith("http"):
        return True
    if _TOA_URL_RE.search(lower_url):
        return True
    if title and _TOA_TITLE_RE.search(title.lower()):
        return True
    return False
