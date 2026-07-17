"""Structured tracking of retrieved legal sources for citation grounding."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, Literal
from urllib.parse import urlparse, urlunparse

from pydantic import BaseModel, Field

from deep_research_from_scratch.domain_policy import (
    is_restricted_domain,
    is_trusted_domain,
    is_trusted_news_domain,
    is_trusted_paywall_domain,
    is_untrusted_paywall_domain,
)

AuthorityTier = Literal["primary", "secondary", "unknown"]

_PRIMARY_DOMAINS = (
    # Supreme Court & central repositories
    "indiankanoon.org",
    "indiacode.nic.in",
    "digiscr.sci.gov.in",
    "main.sci.gov.in",
    "sci.gov.in",
    # Central Gazette + key regulators whose official notifications ARE the
    # primary authority for rate/fee/schedule questions. Most are .gov.in/.nic.in
    # (already primary via the suffix check below), but RBI publishes on .org.in
    # — without this, repo-rate/regulatory answers sourced from rbi.org.in were
    # ranked non-primary and tripped the "0 primary sources" refusal.
    "egazette.gov.in",
    "rbi.org.in",
    # Major state High Court official sites — all count as primary
    "delhihighcourt.nic.in",
    "bombayhighcourt.nic.in",
    "calcuttahighcourt.gov.in",
    "allahabadhighcourt.gov.in",
    "hcmadras.tn.gov.in",
    "karnatakajudiciary.kar.nic.in",
    "highcourtofap.gov.in",
    "uttarakhandhighcourt.gov.in",
    "patnahighcourt.gov.in",
    "hcraj.nic.in",
    "ghconline.gov.in",
    "mphc.gov.in",
    "punjabandharyana.nic.in",
    "orissahighcourt.nic.in",
    "kerhc.gov.in",
)

# Supreme Court official domains — used by court-level inference for ranking.
_SC_DOMAINS = ("digiscr.sci.gov.in", "main.sci.gov.in", "sci.gov.in")

# High Court official domains (subset of _PRIMARY_DOMAINS) — used for ranking.
_HC_DOMAINS = (
    "delhihighcourt.nic.in",
    "bombayhighcourt.nic.in",
    "calcuttahighcourt.gov.in",
    "allahabadhighcourt.gov.in",
    "hcmadras.tn.gov.in",
    "karnatakajudiciary.kar.nic.in",
    "highcourtofap.gov.in",
    "uttarakhandhighcourt.gov.in",
    "patnahighcourt.gov.in",
    "hcraj.nic.in",
    "ghconline.gov.in",
    "mphc.gov.in",
    "punjabandharyana.nic.in",
    "orissahighcourt.nic.in",
    "kerhc.gov.in",
)

_SECONDARY_SUFFIXES = (".edu", ".ac.in")

_BLOG_DOMAINS = (
    "lawsikho.com",
    "ipleaders.in",
    "clearias.com",
    "blog.",
    "medium.com",
)

# Paywalled legal databases — block citation unless trusted paywall snippet rules apply.
_PAYWALL_DOMAINS = (
    "jstor.org",
    "heinonline.org",
    "westlaw.com",
    "lexisnexis.com",
    "vlex.com",
)

_BLOCKED_FETCH_MARKERS = (
    "access denied",
    "sign in to continue",
    "sign in or register",
    "subscribe to read",
    "subscription required",
    "login to access",
    "403 forbidden",
    "paywall",
)

# Site-default / navigation page titles that carry no document information. These
# leak in when a fetch grabs a JS-shell <title> (e.g. an Indian Kanoon judgment
# page whose static <title> is just the site name). They must NEVER overwrite a
# specific title we already captured from the search-result hit.
_GENERIC_TITLE_SUBSTRINGS = (
    "search engine for indian law",
)
_GENERIC_TITLE_EXACT = frozenset(
    {
        "",
        "untitled",
        "indian kanoon",
        "india code",
        "home",
        "skip to main content",
        "access denied",
    }
)


def is_generic_title(title: str | None) -> bool:
    """True when a title is a site-default/navigation label, not a document title."""
    normalized = (title or "").strip().lower()
    if normalized in _GENERIC_TITLE_EXACT:
        return True
    return any(marker in normalized for marker in _GENERIC_TITLE_SUBSTRINGS)


def _prefer_title(current: str | None, candidate: str | None) -> str:
    """Pick the more informative of two titles, never letting a generic one win.

    A specific search-result title (e.g. "Section 302 in The Indian Penal Code,
    1860") must survive a later merge with a generic fetched page title (e.g.
    "Indian Kanoon - Search engine for Indian Law").
    """
    cur = (current or "").strip()
    cand = (candidate or "").strip()
    cur_ok = bool(cur) and not is_generic_title(cur)
    cand_ok = bool(cand) and not is_generic_title(cand)
    if cur_ok and not cand_ok:
        return cur
    if cand_ok and not cur_ok:
        return cand
    # Both specific (keep the stable existing one) or both generic (any non-empty).
    return cur or cand or "Untitled"


class RetrievedSource(BaseModel):
    """One legal source discovered or fetched during research."""

    url: str
    title: str = "Untitled"
    authority_tier: AuthorityTier = "unknown"
    fetched: bool = False
    citation: str | None = None
    excerpt: str = ""
    source_type: str = "web"
    access_denied: bool = False
    retrieved_at: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    source_index: int = 0
    validation: Any = None
    # Derived (deep-research ranking only) — inferred from citation/title/url, not
    # from any retrieval metadata, since the corpus has no machine-readable court/year.
    court_level: str = ""
    decision_year: int | None = None


def is_paywall_url(url: str) -> bool:
    """True for subscription legal databases (trusted or untrusted)."""
    return is_trusted_paywall_domain(url) or is_untrusted_paywall_domain(url)


def is_blocking_paywall_for_citation(url: str) -> bool:
    """True when an unfetched URL must not be cited from search snippets alone."""
    if is_trusted_paywall_domain(url):
        return False
    host = urlparse(url or "").netloc.lower()
    if not host:
        return False
    return any(domain in host for domain in _PAYWALL_DOMAINS) or is_untrusted_paywall_domain(url)


def is_blocked_fetch_content(text: str) -> bool:
    """True when fetched body looks like a login/paywall/error page."""
    body = (text or "").strip()
    if not body or "Placeholder" in body:
        return True
    if len(body) < 40:
        return True
    lower = body.lower()
    return any(marker in lower for marker in _BLOCKED_FETCH_MARKERS)


def filter_citable_sources(
    sources: list[RetrievedSource] | None,
    *,
    min_trust_score: int | None = None,
    min_relevance_score: int | None = None,
    require_usable: bool = True,
) -> list[RetrievedSource]:
    """Sources the memo writer may cite — excludes unfetched paywall URLs and low-trust sources."""
    from deep_research_from_scratch.config import config as app_config

    min_trust = min_trust_score if min_trust_score is not None else app_config.MIN_TRUST_SCORE
    min_relevance = (
        min_relevance_score
        if min_relevance_score is not None
        else app_config.MIN_RELEVANCE_SCORE
    )

    citable: list[RetrievedSource] = []
    for item in sources or []:
        src = item if isinstance(item, RetrievedSource) else RetrievedSource(**item)
        if src.access_denied:
            continue
        if src.validation is not None:
            val = src.validation
            if hasattr(val, "usable"):
                usable_flag = val.usable
                trust = val.trust_score
                relevance = val.relevance_score
            else:
                usable_flag = val.get("usable", True)
                trust = val.get("trust_score", 100)
                relevance = val.get("relevance_score", 100)
            if require_usable and not usable_flag:
                continue
            if trust < min_trust:
                continue
            if relevance < min_relevance:
                continue
        url = (src.url or "").strip()
        lower_url = url.lower()
        if "indiankanoon.org" in lower_url or "indiacode.nic.in" in lower_url:
            canon = canonicalize_legal_url(url)
            if not canon:
                # Search/browse page on a primary host — never citeable (would 404).
                continue
            if canon != url:
                src = src.model_copy(update={"url": canon})

        if src.fetched:
            citable.append(src)
        elif is_restricted_domain(src.url):
            continue
        elif not is_blocking_paywall_for_citation(src.url):
            citable.append(src)
    return citable


def assign_source_indices(sources: list[RetrievedSource]) -> list[RetrievedSource]:
    """Assign stable 1-based citation indices to sources."""
    updated: list[RetrievedSource] = []
    for idx, src in enumerate(sources, 1):
        data = src.model_dump()
        data["source_index"] = idx
        updated.append(RetrievedSource(**data))
    return updated


_INDIANKANOON_DOC_RE = re.compile(
    r"indiankanoon\.org/(?:doc(?:ument)?|docfragment)/(\d+)",
    re.IGNORECASE,
)
_INDIACODE_SEARCH_MARKERS = ("/search", "/browse")


def canonicalize_legal_url(url: str) -> str:
    """Return a stable document URL for known legal hosts, or '' if not a direct document.

    Indian Kanoon: only ``/doc/{id}/`` pages are citeable — search-result URLs 404.
    India Code: only ``show-data`` / ``handle`` / ``actid`` pages carry statute text;
    bare-host and browse/search URLs are rejected.
    Unknown hosts pass through unchanged.
    """
    raw = (url or "").strip()
    if not raw.startswith("http"):
        return raw

    lower = raw.lower()
    parsed = urlparse(raw)

    if "indiankanoon.org" in lower:
        # A real judgment/statute lives at /doc/{id}/ or /docfragment/{id}/ (the latter
        # carries a ?formInput= highlight param, so check the doc id before search markers).
        match = _INDIANKANOON_DOC_RE.search(raw)
        if match:
            return f"https://indiankanoon.org/doc/{match.group(1)}/"
        # No document id → a /search results page or some other non-citeable path.
        return ""

    if "indiacode.nic.in" in lower:
        if any(marker in lower for marker in _INDIACODE_SEARCH_MARKERS):
            return ""
        if "actid=" in lower or "/handle/" in lower or "show-data" in lower:
            host = parsed.netloc.lower()
            if host == "indiacode.nic.in":
                host = "www.indiacode.nic.in"
            return urlunparse(
                (parsed.scheme or "https", host, parsed.path, "", parsed.query, "")
            )
        return ""

    return raw


def is_direct_legal_document_url(url: str) -> bool:
    """True when the URL points at a citeable document, not a search/browse page."""
    canon = canonicalize_legal_url(url)
    return bool(canon and canon.startswith("http"))


def normalize_url(url: str) -> str:
    """Normalize URL for deduplication."""
    canonical = canonicalize_legal_url(url)
    target = canonical if canonical else (url or "").strip()
    parsed = urlparse(target.rstrip("/"))
    if not parsed.netloc:
        return target.lower()
    path = parsed.path.rstrip("/") or ""
    return f"{parsed.scheme}://{parsed.netloc.lower()}{path}"


def classify_authority_tier(url: str, metadata: dict[str, Any] | None = None) -> AuthorityTier:
    """Classify a URL by legal authority tier."""
    if is_restricted_domain(url):
        return "unknown"

    metadata = metadata or {}
    backend = str(metadata.get("backend", "")).lower()
    if backend == "indiankanoon":
        return "primary"

    host = urlparse(url or "").netloc.lower()
    if not host:
        return "unknown"

    if is_trusted_news_domain(url):
        return "secondary"

    for domain in _PRIMARY_DOMAINS:
        if domain in host or host.endswith(domain):
            return "primary"

    if is_trusted_domain(url):
        return "primary"

    if host.endswith(".gov.in") or host.endswith(".nic.in"):
        return "primary"

    for blog in _BLOG_DOMAINS:
        if blog in host:
            return "unknown"

    for suffix in _SECONDARY_SUFFIXES:
        if host.endswith(suffix):
            return "secondary"

    return "unknown"


def infer_source_type(url: str, metadata: dict[str, Any] | None = None) -> str:
    """Infer source type label from URL and metadata."""
    metadata = metadata or {}
    backend = str(metadata.get("backend", "")).lower()
    if backend == "indiankanoon":
        return "indiankanoon"
    if backend == "semantic":
        return "semantic"

    host = urlparse(url or "").netloc.lower()
    if "indiacode.nic.in" in host:
        return "indiacode"
    if "digiscr.sci.gov.in" in host or "sci.gov.in" in host:
        return "escr"
    return "web"


# ── Authority + recency ranking (deep research only) ──────────────────────────
#
# Our retrieval corpus has no machine-readable court level or decision year, so we
# DERIVE both deterministically from the citation string, title, and URL we already
# store. This lets the deep pipeline order sources Statute → Supreme Court → High
# Court (newest-first) so that [1] is always the most authoritative, most recent
# authority. Nothing here calls the network or an LLM.

# Supreme Court reporter signatures (neutral + reporter citations resolve to SC).
_SC_CITATION_RE = re.compile(
    r"\b\d{4}\s+INSC\s+\d+\b"            # 2024 INSC 99
    r"|\(\d{4}\)\s+\d+\s+SCC\b"          # (2019) 5 SCC 1  (plain SCC reporter = SC)
    r"|\b\d{4}\s+SCC\s+OnLine\s+SC\b"    # 2023 SCC OnLine SC 1234
    r"|\bAIR\s+\d{4}\s+SC\s+\d+\b"       # AIR 2005 SC 1234
    r"|\(\d{4}\)\s+\d+\s+SCR\s+\d+\b"    # (2021) 1 SCR 100
    r"|\bSCC\s*\(Cri\)\b",              # SCC (Cri)
    re.IGNORECASE,
)

# High Court reporter signatures (neutral HC + state AIR/ILR/DLT/SCC OnLine <state>).
_HC_CITATION_RE = re.compile(
    r"\b\d{4}:[A-Z]{2,6}HC:\d+\b"                       # 2023:UKHC:1234
    r"|\bAIR\s+\d{4}\s+(?!SC\b)[A-Z][A-Za-z]{1,6}\s+\d+\b"  # AIR 2010 All 56
    r"|\bILR\b"
    r"|\bDLT\b"
    r"|\b\d{4}\s+SCC\s+OnLine\s+(?!SC\b)[A-Z][A-Za-z]+\b",  # 2022 SCC OnLine Del 1
    re.IGNORECASE,
)

_YEAR_RE = re.compile(r"\b(?:19\d{2}|20\d{2})\b")

# Statute first (governing law), then SC, then HC, then unspecified courts, then rest.
_COURT_RANK: dict[str, int] = {
    "Statute": 0,
    "Supreme Court": 1,
    "High Court": 2,
    "Court (unspecified)": 3,
    "": 4,
}


def infer_decision_year(src: RetrievedSource) -> int | None:
    """Best-effort decision/report year derived from citation, then title, then excerpt.

    Citation is most reliable (its first year token is the report year). Indian
    Kanoon titles end with '... on 24 April, 1973', so we take the LAST year there.
    """
    if src.citation:
        match = _YEAR_RE.search(src.citation)
        if match:
            return int(match.group(0))
    if src.title:
        years = _YEAR_RE.findall(src.title)
        if years:
            return int(years[-1])
    if src.excerpt:
        match = _YEAR_RE.search(src.excerpt[:300])
        if match:
            return int(match.group(0))
    return None


def infer_court_level(src: RetrievedSource) -> str:
    """Classify a source as Statute / Supreme Court / High Court / unspecified court.

    Uses source_type, citation reporter patterns, official domains, and title text —
    all data already on the RetrievedSource. Returns "" when nothing matches.
    """
    if src.source_type == "indiacode":
        return "Statute"

    citation_and_title = f"{src.citation or ''} {src.title or ''}".strip()
    url_low = (src.url or "").lower()
    title_low = (src.title or "").lower()

    if (
        any(domain in url_low for domain in _SC_DOMAINS)
        or "supreme court" in title_low
        or _SC_CITATION_RE.search(citation_and_title)
    ):
        return "Supreme Court"

    if (
        "high court" in title_low
        or any(domain in url_low for domain in _HC_DOMAINS)
        or _HC_CITATION_RE.search(citation_and_title)
    ):
        return "High Court"

    if src.source_type in ("indiankanoon", "escr") and " v" in title_low:
        return "Court (unspecified)"
    return ""


def extract_supreme_court_citations(text: str) -> list[str]:
    """Return Supreme Court reporter citations embedded anywhere in ``text``.

    Lower-court judgments routinely quote/rely on binding SC precedent in their
    reasoning. Surfacing those embedded SC citations lets the writer offer the
    leading apex-court authority even when the initial search only returned the
    High Court decision that cites it.
    """
    found: list[str] = []
    seen: set[str] = set()
    for match in _SC_CITATION_RE.finditer(text or ""):
        cite = re.sub(r"\s+", " ", match.group(0)).strip()
        key = cite.upper()
        if key not in seen:
            seen.add(key)
            found.append(cite)
    return found


def rank_sources_by_authority(
    sources: list[RetrievedSource],
    resolved_entity: Any | None = None,
) -> list[RetrievedSource]:
    """Return sources ordered by authority, legal significance, then recency.

    Each source is annotated with derived ``court_level`` and ``decision_year``.
    When ``resolved_entity`` is provided, landmark proceedings and final judgments
    rank above routine procedural orders.
    """
    from deep_research_from_scratch.validation.models import ResolvedEntity

    resolved: ResolvedEntity | None = None
    if resolved_entity is not None:
        resolved = (
            resolved_entity
            if isinstance(resolved_entity, ResolvedEntity)
            else ResolvedEntity(**resolved_entity)
        )

    enriched: list[RetrievedSource] = []
    for src in sources or []:
        node = src if isinstance(src, RetrievedSource) else RetrievedSource(**src)
        enriched.append(
            node.model_copy(
                update={
                    "court_level": infer_court_level(node),
                    "decision_year": infer_decision_year(node),
                }
            )
        )

    landmark_terms: list[str] = []
    if resolved:
        landmark_terms = [
            t.lower()
            for t in (resolved.landmark_candidates + resolved.aliases + [resolved.entity])
            if t
        ]

    _FINALITY_KEYWORDS = ("conviction", "judgment", "sentenced", "acquittal", "confirmed")
    _PROCEDURAL_KEYWORDS = ("bail", "adjourn", "procedural", "interim", "listing", "mention")

    def _significance_boost(src: RetrievedSource) -> int:
        blob = f"{src.title} {src.excerpt}".lower()
        boost = 0
        if landmark_terms and any(term in blob for term in landmark_terms):
            boost += 3
        if any(kw in blob for kw in _FINALITY_KEYWORDS):
            boost += 2
        if any(kw in blob for kw in _PROCEDURAL_KEYWORDS):
            boost -= 2
        return boost

    def _sort_key(src: RetrievedSource) -> tuple[int, int, int, int]:
        rank = _COURT_RANK.get(src.court_level, 4)
        year = src.decision_year or 0
        sig = -_significance_boost(src)
        return (rank, sig, -year, 0 if src.fetched else 1)

    return sorted(enriched, key=_sort_key)


def _merge_one(existing: RetrievedSource, incoming: RetrievedSource) -> RetrievedSource:
    """Merge two entries for the same URL, preferring richer fetched data."""
    data = existing.model_dump()
    inc = incoming.model_dump()
    for key, value in inc.items():
        if key == "fetched":
            data[key] = existing.fetched or incoming.fetched
        elif key == "access_denied":
            data[key] = existing.access_denied or incoming.access_denied
        elif key == "excerpt":
            if len(incoming.excerpt) > len(existing.excerpt):
                data[key] = incoming.excerpt
        elif key == "citation":
            data[key] = incoming.citation or existing.citation
        elif key == "title":
            data[key] = _prefer_title(existing.title, incoming.title)
        elif value not in (None, "", "Untitled", "unknown", "web", False):
            data[key] = value
    # A blocked FETCH must not un-cite a source whose search snippet is intact:
    # the snippet is real public content and stays citable (rendered downstream
    # as "snippet only — unverified"). Paywall exclusion is enforced separately
    # by filter_citable_sources' unfetched-paywall check.
    if data.get("access_denied") and not data.get("fetched") and str(data.get("excerpt") or "").strip():
        data["access_denied"] = False
    return RetrievedSource(**data)


CLEAR_RETRIEVED_SOURCES_URL = "urn:nyaya:clear-retrieved-sources"


def clear_retrieved_sources_sentinel() -> RetrievedSource:
    """Sentinel source used with merge_retrieved_sources to wipe the session pool."""
    return RetrievedSource(
        url=CLEAR_RETRIEVED_SOURCES_URL,
        title="",
        fetched=False,
        source_type="web",
    )


def merge_retrieved_sources(
    left: list[RetrievedSource] | None,
    right: list[RetrievedSource] | None,
) -> list[RetrievedSource]:
    """Reducer: merge source lists by normalized URL.

    If ``right`` contains the clear sentinel URL, prior ``left`` sources are
    discarded and only non-sentinel items from ``right`` are kept.
    """
    right_list = list(right or [])
    clear = False
    kept_right: list[RetrievedSource] = []
    for item in right_list:
        src = item if isinstance(item, RetrievedSource) else RetrievedSource(**item)
        if (src.url or "").strip() == CLEAR_RETRIEVED_SOURCES_URL:
            clear = True
            continue
        kept_right.append(src)

    merged: dict[str, RetrievedSource] = {}
    seed = kept_right if clear else list(left or []) + kept_right

    for item in seed:
        src = item if isinstance(item, RetrievedSource) else RetrievedSource(**item)
        key = normalize_url(src.url)
        if not key:
            continue
        existing = merged.get(key)
        merged[key] = _merge_one(existing, src) if existing else src
    return list(merged.values())


def normalize_search_hit(hit: Any) -> dict[str, Any]:
    """Coerce MCP dict hits, platform RetrievalResult, or RetrievedSource to a dict.

    The platform gateway wraps search hits as ``RetrievalResult`` (``content`` field)
    while the research graph expects MCP-shaped dicts (``text_snippet``). Calling
    ``.get()`` on model objects caused entity verification and recovery searches to
    fail with attribute errors.
    """
    if isinstance(hit, dict):
        return hit
    if isinstance(hit, RetrievedSource):
        metadata: dict[str, Any] = {}
        if hit.citation:
            metadata["citation"] = hit.citation
        if hit.authority_tier:
            metadata["authority_tier"] = hit.authority_tier
        return {
            "url": hit.url,
            "title": hit.title,
            "text_snippet": hit.excerpt or "",
            "source_id": hit.url,
            "metadata": metadata,
            "source_type": hit.source_type or "web",
        }
    if hasattr(hit, "model_dump"):
        data = dict(hit.model_dump())
        if "text_snippet" not in data and data.get("content"):
            data["text_snippet"] = data["content"]
        if not data.get("source_id") and data.get("url"):
            data["source_id"] = data["url"]
        meta = dict(data.get("metadata") or {})
        if data.get("citation") and "citation" not in meta:
            meta["citation"] = data["citation"]
        data["metadata"] = meta
        return data
    title = str(getattr(hit, "title", "") or "")
    url = str(getattr(hit, "url", "") or getattr(hit, "source_id", "") or "")
    snippet = str(
        getattr(hit, "text_snippet", None)
        or getattr(hit, "content", None)
        or getattr(hit, "excerpt", None)
        or ""
    )
    metadata = getattr(hit, "metadata", None) or {}
    if not isinstance(metadata, dict):
        metadata = {}
    return {
        "title": title,
        "url": url,
        "text_snippet": snippet,
        "source_id": url,
        "metadata": metadata,
    }


def sources_from_search_hits(hits: list[Any]) -> list[RetrievedSource]:
    """Build registry entries from MCP search result dicts or platform models."""
    sources: list[RetrievedSource] = []
    for hit in hits:
        normalized = normalize_search_hit(hit)
        url = str(normalized.get("url") or normalized.get("source_id") or "").strip()
        if not url or not url.startswith("http"):
            continue
        if is_restricted_domain(url):
            continue
        # Drop search/browse pages and canonicalize document URLs for primary hosts.
        canon = canonicalize_legal_url(url)
        if not canon:
            continue
        url = canon
        metadata = normalized.get("metadata") or {}
        citation = metadata.get("citation")
        sources.append(
            RetrievedSource(
                url=url,
                title=str(normalized.get("title") or "Untitled"),
                authority_tier=classify_authority_tier(url, metadata),
                fetched=False,
                citation=str(citation) if citation else None,
                excerpt=str(normalized.get("text_snippet") or "")[:2000],
                source_type=infer_source_type(url, metadata),
            )
        )
    return sources


# Origin durably refused the fetch (auth wall, bot block, legal block).
# 429 is deliberately absent: rate limits are transient, and access_denied
# propagates through source merging and would permanently un-cite a source
# whose search snippet is still perfectly usable.
_BLOCKED_FETCH_STATUS_CODES = {401, 403, 407, 451}

# Bodies shorter than this are bot-block interstitials or error stubs (observed
# 100-310 chars), not the page content, even when the server didn't flag them
# (stale cache, old server). Real short pages start around 490 chars.
_MIN_FETCH_TEXT_CHARS = 350


def source_from_fetch(url: str, data: dict[str, Any], excerpt_limit: int) -> RetrievedSource | None:
    """Build or update a registry entry from a fetch response."""
    # Prefer the post-redirect URL the server actually landed on, then canonicalize
    # so the citation links to the document page rather than the search URL we fetched.
    landed = str(data.get("url") or url)
    resolved = canonicalize_legal_url(landed) or canonicalize_legal_url(url) or landed
    full_text = str(data.get("full_text") or "")
    meta = data.get("metadata") or {}
    degraded = bool(meta.get("degraded"))
    blocked_status = meta.get("status_code") in _BLOCKED_FETCH_STATUS_CODES
    if is_blocked_fetch_content(full_text) or (degraded and blocked_status):
        return RetrievedSource(
            url=resolved,
            title=str(data.get("title") or resolved),
            authority_tier=classify_authority_tier(resolved, data.get("metadata")),
            fetched=False,
            excerpt="",
            source_type=infer_source_type(resolved, data.get("metadata")),
            access_denied=True,
        )
    title = str(data.get("title") or resolved)
    if degraded or len(full_text.strip()) < _MIN_FETCH_TEXT_CHARS:
        # Thin content: keep the source registered (the search-hit snippet stays
        # usable) but do not count it as a fetched, citable document.
        return RetrievedSource(
            url=resolved,
            title=title,
            authority_tier=classify_authority_tier(resolved, meta),
            fetched=False,
            excerpt="",
            source_type=infer_source_type(resolved, meta),
        )
    return RetrievedSource(
        url=resolved,
        title=title,
        authority_tier=classify_authority_tier(resolved, meta),
        fetched=True,
        citation=meta.get("citation"),
        excerpt=full_text[:excerpt_limit],
        source_type=infer_source_type(resolved, meta),
    )


def count_fetches(sources: list[RetrievedSource]) -> tuple[int, int]:
    """Return (total_fetches, primary_fetches) from a source list."""
    fetched = [s for s in sources if s.fetched]
    primary = [s for s in fetched if s.authority_tier == "primary"]
    return len(fetched), len(primary)


def has_primary_search_urls(sources: list[RetrievedSource]) -> bool:
    """True if any registered (not yet fetched) source is primary tier."""
    return any(s.authority_tier == "primary" for s in sources)


_SOURCE_TYPE_LABELS: dict[str, str] = {
    "indiankanoon": "Indian Kanoon",
    "indiacode": "India Code",
    "escr": "eSCR",
    "semantic": "Semantic",
    "web": "web",
}


def citation_label(src: RetrievedSource, index: int) -> str:
    """Return the source-type-qualified inline citation token, e.g. [Indian Kanoon:1].

    Encodes the source origin in the label so readers can immediately tell whether a
    citation comes from statute text (India Code), case law (Indian Kanoon), etc.
    """
    stype = (src.source_type or "web").lower()
    label = _SOURCE_TYPE_LABELS.get(stype, stype.title())
    return f"[{label}:{index}]"


def format_writer_source_registry(sources: list[RetrievedSource]) -> str:
    """Format fetched sources as the ONLY authorities the memo writer may cite."""
    sources = filter_citable_sources(sources)
    if not sources:
        return (
            "(No sources were retrieved. Do NOT cite any case, statute, or section. "
            "For every legal point write: 'NOT FOUND in retrieved sources — "
            "independent verification required.')"
        )

    fetched = [s for s in sources if s.fetched]
    unfetched = [s for s in sources if not s.fetched]

    lines = [
        "Use ONLY the labelled sources below. Inline citations MUST use the EXACT label shown",
        "(e.g. [Indian Kanoon:1], [India Code:2]). NEVER write [1] alone — always include the",
        "source-type prefix as shown in the registry.",
        f"Total: {len(sources)} registered ({len(fetched)} fetched, {len(unfetched)} snippet-only).",
        "",
    ]
    for index, src in enumerate(sources, 1):
        lbl = citation_label(src, index)
        if src.fetched:
            status = f"FETCHED — cite freely with inline {lbl}"
        else:
            status = f"SNIPPET ONLY — cite as {lbl} but append '(snippet only — unverified)' after the citation"
        lines.append(f"{lbl} {src.title}")
        lines.append(f"  URL: {src.url}")
        lines.append(f"  Status: {status} | Tier: {src.authority_tier}")
        if src.court_level or src.decision_year:
            court = src.court_level or "Court"
            court_year = f"{court}, {src.decision_year}" if src.decision_year else court
            lines.append(f"  Court/Year: {court_year}")
        if src.citation:
            lines.append(f"  Citation: {src.citation}")
        if src.excerpt:
            lines.append(f"  Excerpt: {src.excerpt[:600]}")
        lines.append("")

    # Surface apex-court authority embedded inside lower-court excerpts so the
    # writer can offer the leading Supreme Court case even when search only
    # returned the High Court decision that relies on it (P2 #3).
    try:
        from deep_research_from_scratch.validation.court_consistency import (
            format_embedded_authority_hint,
        )

        hint = format_embedded_authority_hint(sources)
        if hint:
            lines.append(hint)
            lines.append("")
    except Exception:
        pass

    return "\n".join(lines).rstrip()


def build_verification_corpus(
    notes: list[str],
    raw_notes: list[str],
    sources: list[RetrievedSource],
) -> str:
    """Combine all grounding text used for verification checks."""
    parts: list[str] = []
    parts.extend(notes or [])
    parts.extend(raw_notes or [])
    for src in sources or []:
        parts.append(f"URL: {src.url}")
        if src.title:
            parts.append(src.title)
        if src.citation:
            parts.append(src.citation)
        if src.excerpt:
            parts.append(src.excerpt)
    return "\n".join(parts)


_CASE_NAME_PATTERN = re.compile(
    r"\b[A-Z][A-Za-z0-9&\.\'\-\s]{2,60}\s+v\.?\s+(?:State\s+of\s+)?[A-Za-z][A-Za-z\s&\.\']{1,60}\b"
)

# Matches both plain [n] and source-type-qualified [Label:n] citations
_INLINE_CITATION_PATTERN = re.compile(r"\[(?:[A-Za-z][A-Za-z\s]*:\s*)?(\d+)\]")

_CITATION_PATTERNS = [
    # Neutral Supreme Court citation (e.g. "2024 INSC 101")
    r"\b\d{4}\s+INSC\s+\d+\b",
    # SCC Online with court code (e.g. "2023 SCC OnLine SC 1234")
    r"\b\d{4}\s+SCC\s+OnLine\s+[A-Z][A-Za-z]*\s+\d+\b",
    # SCC reporter (e.g. "(2019) 5 SCC 1")
    r"\(\d{4}\)\s+\d+\s+SCC\s+\d+\b",
    # SCC Criminal (e.g. "(2020) 3 SCC (Cri) 45")
    r"\(\d{4}\)\s+\d+\s+SCC\s*\(Cri\)\s+\d+\b",
    # AIR Supreme Court (e.g. "AIR 2005 SC 1234")
    r"\bAIR\s+\d{4}\s+SC\s+\d+\b",
    # AIR High Court (e.g. "AIR 2010 All 56", "AIR 2015 Del 78")
    r"\bAIR\s+\d{4}\s+[A-Z][A-Za-z]{1,6}\s+\d+\b",
    # Indian Law Reports (e.g. "ILR 2020 Delhi 101", "ILR (2018) MP 35")
    r"\bILR\s+(?:\(\d{4}\)\s+|\d{4}\s+)[A-Z][A-Za-z]*\s+\d+\b",
    # Manupatra neutral citation (e.g. "MANU/SC/0123/2022", "MANU/UL/0045/2021")
    r"\bMANU/[A-Z]{2,4}/\d{4}/\d{4}\b",
    # Criminal Law Journal (e.g. "CriLJ 2019 SC 450", "(2020) CriLJ 1200")
    r"\bCri(?:minal\s+)?LJ\s+\d{4}\s+[A-Z][A-Za-z]*\s+\d+\b",
    r"\(\d{4}\)\s+Cri(?:minal\s+)?LJ\s+\d+\b",
    # Delhi Law Times (e.g. "(2022) 4 DLT 56")
    r"\(\d{4}\)\s+\d+\s+DLT\s+\d+\b",
    # All India Reporter High Court short forms (e.g. "AIR 2018 Utt 10")
    r"\bAIR\s+\d{4}\s+Utt(?:arakhand)?\s+\d+\b",
    # Neutral High Court citations e.g. "2023:UKHC:1234"
    r"\b\d{4}:[A-Z]{2,6}HC:\d+\b",
    # SCR (Supreme Court Reports) e.g. "(2021) 1 SCR 100"
    r"\(\d{4}\)\s+\d+\s+SCR\s+\d+\b",
]


def _normalize_citation(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip().upper()


def extract_citations(text: str) -> list[str]:
    """Extract normalized case citations from text."""
    found: set[str] = set()
    for pattern in _CITATION_PATTERNS:
        for match in re.findall(pattern, text or "", flags=re.IGNORECASE):
            found.add(_normalize_citation(match))
    return sorted(found)


_NOISE_PREFIXES = (
    "AS HELD IN ",
    "AS PER ",
    "IN RE ",
    "SEE ",
    "PER ",
    "UNDER ",
    "ACCORDING TO ",
)


def extract_case_names(text: str) -> list[str]:
    """Extract normalized case names from text."""
    found: set[str] = set()
    for match in _CASE_NAME_PATTERN.findall(text or ""):
        normalized = re.sub(r"\s+", " ", match).strip().upper()
        for prefix in _NOISE_PREFIXES:
            if normalized.startswith(prefix):
                normalized = normalized[len(prefix) :].strip()
        if len(normalized) > 8 and " V " in normalized:
            found.add(normalized)
    return sorted(found)


def extract_inline_citation_numbers(text: str) -> list[int]:
    """Extract inline [n] citation numbers from memo text."""
    return sorted({int(m) for m in _INLINE_CITATION_PATTERN.findall(text or "")})


def extract_sources_section_urls(text: str) -> dict[int, str]:
    """Parse Table of Authorities / ### Sources section mapping citation index to URL.

    Handles both the old plain [n] format and the new [Label:n] format, as well as
    bare URLs and URLs embedded in markdown links [Title](URL).
    """
    mapping: dict[int, str] = {}
    in_sources = False
    for line in (text or "").splitlines():
        stripped = line.strip()
        lo = stripped.lower()
        if lo.startswith("### sources") or lo.startswith("## table of authorities"):
            in_sources = True
            continue
        if in_sources and stripped.startswith("## ") and not lo.startswith("## table"):
            break
        # Match the [n] / [Label:n] citation token anywhere on the line. The token
        # may lead the entry or trail the title link ("[Title](url) [Label:n]"); a
        # bracket ending in digits (e.g. "[Indian Kanoon:1]") never collides with a
        # title link bracket, which always ends in letters ("...India Code]").
        label_match = re.search(r"\[(?:[A-Za-z][A-Za-z\s]*:\s*)?(\d+)\]", stripped)
        if label_match:
            n = int(label_match.group(1))
            # Find URL bare or inside a markdown link parenthesis
            url_match = re.search(r"https?://[^\s\)\]>]+", stripped)
            if url_match:
                mapping[n] = url_match.group(0).rstrip(").,")
    return mapping


_REDACTED_CITATION = "[CITATION REMOVED — not in retrieved sources]"


def redact_fabricated_citations(report: str, fabricated: list[str]) -> str:
    """Replace fabricated citations with a visible redaction marker."""
    if not fabricated:
        return report

    result = report or ""
    for citation in fabricated:
        parts = citation.strip().split()
        if not parts:
            continue
        pattern = r"\s+".join(re.escape(part) for part in parts)
        result = re.sub(pattern, _REDACTED_CITATION, result, flags=re.IGNORECASE)
    return result
