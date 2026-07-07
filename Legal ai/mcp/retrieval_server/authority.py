"""Authority tier classification and ranking boosts for search results."""

from __future__ import annotations

from urllib.parse import urlparse

from mcp.retrieval_server.domain_policy import (
    TRUSTED_DOMAINS,
    is_trusted_domain,
    is_trusted_news_domain,
)
from mcp.retrieval_server.models import SearchResult

_BLOG_DOMAINS = (
    "lawsikho.com",
    "ipleaders.in",
    "clearias.com",
    "medium.com",
)


def classify_result_tier(result: SearchResult) -> str:
    """Return authority tier label for a search result."""
    metadata = result.metadata or {}
    backend = str(metadata.get("backend", "")).lower()
    if backend in ("indiankanoon", "escr", "indiacode", "supremecourt"):
        return "primary"

    url = result.url or ""
    if is_trusted_news_domain(url):
        return "secondary"

    url_lower = url.lower()
    for domain in TRUSTED_DOMAINS:
        if domain in url_lower:
            return "primary"
    if url_lower.endswith(".gov.in") or url_lower.endswith(".nic.in"):
        return "primary"

    host = urlparse(url_lower).netloc.lower()
    for blog in _BLOG_DOMAINS:
        if blog in host:
            return "unknown"
    if host.endswith(".edu") or host.endswith(".ac.in"):
        return "secondary"
    return "unknown"


def authority_score_boost(result: SearchResult) -> float:
    """Compute relevance score boost/penalty from authority tier."""
    metadata = result.metadata or {}
    backend = str(metadata.get("backend", "")).lower()
    url = (result.url or "").lower()

    boost = 0.0
    if backend == "indiankanoon":
        boost += 0.35
    if "indiacode.nic.in" in url or "digiscr.sci.gov.in" in url:
        boost += 0.30
    elif url.endswith(".gov.in") or url.endswith(".nic.in"):
        boost += 0.25
    elif is_trusted_domain(url):
        boost += 0.15

    host = urlparse(url).netloc.lower()
    for blog in _BLOG_DOMAINS:
        if blog in host:
            boost -= 0.40
            break
    return boost


def apply_authority_metadata(result: SearchResult) -> SearchResult:
    """Attach authority tier metadata and boosted score to a result."""
    tier = classify_result_tier(result)
    metadata = dict(result.metadata or {})
    metadata["authority_tier"] = tier
    boosted = round(
        min(max(result.relevance_score + authority_score_boost(result), 0.0), 1.0),
        2,
    )
    return result.model_copy(update={"metadata": metadata, "relevance_score": boosted})
