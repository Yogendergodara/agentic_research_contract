"""Search authoritative Indian legal websites via public web search (no API key).

Uses SearXNG site-restricted queries to discover judgments and statutes on
official and widely-used primary sources, then returns normalized hits for the
unified search fan-out. Full text is retrieved separately via fetch_url.

Escalation ladder
-----------------
Every tier is tried, in order, ONLY when every earlier tier came back empty —
this keeps the common case fast while guaranteeing we exhaust every configured
trusted source before the caller is allowed to fall back to LLM-only answers.

  Tier-0 (always):     indiankanoon, indiacode, digiscr, sci.gov.in — 5 domains.
  Tier-1 (if T0 empty): trusted publishers (barandbench, livelaw, verdictum,
                        lawbeat, casemine, aironline, legal ET) — 8 domains.
  Tier-2 (if T0+T1 empty): paywalled legal databases (manupatra, scconline,
                        thomsonreuters) + statutory regulators (rbi.org.in,
                        prsindia.org, egazette.gov.in) — 7 domains. Even a
                        paywalled hit's search snippet is citable as
                        "snippet only — unverified".

Deliberately excluded even at the last resort: the 16 individual High Court
sites (OFFICIAL_FALLBACK_HC_DOMAINS) — indiankanoon.org already indexes every
Indian court, so querying them individually is redundant and would blow the
wall-clock budget for no incremental coverage.

Wall-clock ceiling: LEGAL_AUTHORITY_GLOBAL_TIMEOUT (see config/compose).
"""

from __future__ import annotations

import asyncio
import time
from typing import Any
from urllib.parse import urlparse

import httpx

from mcp.retrieval_server.domain_policy import (
    TIER0_OFFICIAL_DOMAINS,
    TIER1_TRUSTED_PUBLISHER_DOMAINS,
    TIER2_REGULATOR_DOMAINS,
    TIER2_TRUSTED_DATABASE_DOMAINS,
    is_restricted_domain,
)
from mcp.retrieval_server.integrations.web_search import (
    _duckduckgo_search_sync,
    searxng_search,
)
from mcp.retrieval_server.logging_setup import get_logger, truncate

logger = get_logger(__name__)

# ── Domain tiers (see domain_policy.py) ──────────────────────────────────────

# Focused on retrieval quality, not breadth. One variant per tier: every extra
# expansion multiplies the site: fan-out and pushes the upstream engines into
# CAPTCHA suspension, after which ALL searches return 0 for minutes.
_QUERY_EXPANSIONS: tuple[str, ...] = (
    "{query}",
    "{query} judgment",
    "{query} act section",
)

_MAX_TIER0_EXPANSIONS = 1
_MAX_TIER1_EXPANSIONS = 1
_MAX_TIER2_EXPANSIONS = 1

# Last-resort tier, only queried when tier-0 AND tier-1 both come up empty:
# paywalled legal databases + statutory regulators. Combined so both are tried
# together before the caller is allowed to fall back to an LLM-only answer.
TIER2_DOMAINS: tuple[tuple[str, str], ...] = (
    TIER2_TRUSTED_DATABASE_DOMAINS + TIER2_REGULATOR_DOMAINS
)


def _expand_queries(query: str, max_count: int) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for template in _QUERY_EXPANSIONS:
        if len(result) >= max_count:
            break
        variant = template.format(query=query).strip()
        if variant not in seen:
            seen.add(variant)
            result.append(variant)
    return result


def _url_matches_domain(url: str, domain: str) -> bool:
    host = urlparse(url).netloc.lower()
    return host == domain or host.endswith(f".{domain}")


def _normalize_hit(
    item: dict[str, Any], domain: str, backend: str, rank: int
) -> dict[str, Any] | None:
    url = str(item.get("url") or item.get("href") or "").strip()
    if not url or not _url_matches_domain(url, domain):
        return None
    if is_restricted_domain(url):
        return None
    title = str(item.get("title") or "Untitled")
    snippet = str(item.get("snippet") or item.get("body") or "")
    return {
        "url": url,
        "title": title,
        "snippet": snippet,
        "score": max(0.55, 0.92 - rank * 0.05),
        "engine": backend,
        "metadata": {
            "backend": backend,
            "domain": domain,
            "search_method": "site_restricted_web",
        },
    }


async def _indiankanoon_api_search(
    query: str,
    api_key: str,
    max_results: int,
    http_client: httpx.AsyncClient | None = None,
    timeout: float = 15.0,
) -> tuple[list[dict[str, Any]], bool]:
    """Search IndianKanoon via its official API.

    Returns (results, degraded). Requires INDIANKANOON_API_KEY.
    API docs: https://api.indiankanoon.org/
    """
    if not api_key:
        return [], True

    payload = {"formInput": query, "pagenum": 0}
    headers = {
        "Authorization": f"Token {api_key}",
        "Content-Type": "application/x-www-form-urlencoded",
    }

    try:
        client = http_client or httpx.AsyncClient()
        own_client = http_client is None
        try:
            response = await asyncio.wait_for(
                client.post(
                    "https://api.indiankanoon.org/search/",
                    data=payload,
                    headers=headers,
                    timeout=timeout,
                ),
                timeout=timeout + 5,
            )
            response.raise_for_status()
        finally:
            if own_client:
                await client.aclose()

        data = response.json()
        results: list[dict[str, Any]] = []
        for item in data.get("docs", []):
            doc_id = str(item.get("tid") or "")
            url = f"https://indiankanoon.org/doc/{doc_id}/" if doc_id else ""
            if not url:
                continue
            citation = item.get("citation", "")
            results.append({
                "url": url,
                "title": item.get("title", "Untitled"),
                "snippet": item.get("headline", ""),
                "score": 0.95,
                "engine": "indiankanoon",
                "metadata": {
                    "backend": "indiankanoon",
                    "citation": citation,
                    "authority_tier": "primary",
                },
            })
            if len(results) >= max_results:
                break

        logger.info("indiankanoon api search succeeded", query=truncate(query, 120), count=len(results))
        return results, False

    except Exception as exc:
        logger.warning("indiankanoon api search failed", error=type(exc).__name__, message=str(exc))
        return [], True


class LegalAuthoritySearchClient:
    """Find Indian legal primary sources using site-restricted web search.

    Parameters
    ----------
    call_timeout:
        Per-task timeout for each individual site-search call (seconds).
        A short value avoids a single blocked engine from blocking everything.
    global_timeout:
        Hard wall-clock budget for the entire ``search()`` call (seconds).
        We return whatever we have collected when this fires.
    indiankanoon_api_key:
        Optional IndianKanoon API key. When set, direct API calls supplement the
        web search for Indian case law.
    """

    def __init__(
        self,
        call_timeout: float = 8.0,
        global_timeout: float = 18.0,
        timeout: float | None = None,
        searxng_base_url: str = "",
        indiankanoon_api_key: str = "",
        http_client: httpx.AsyncClient | None = None,
        # kept for backward-compat — ignored (Jina is general-web only; Tavily removed)
        tavily_api_key: str = "",
        brave_api_key: str = "",
        jina_api_key: str = "",
        jina_search_enabled: bool = True,
        searxng_fallback_to_duckduckgo: bool = False,
    ) -> None:
        self._call_timeout = timeout if timeout is not None else call_timeout
        self._global_timeout = global_timeout
        self._searxng_base_url = searxng_base_url
        self._indiankanoon_api_key = indiankanoon_api_key
        self._http_client = http_client
        self._searxng_fallback_to_duckduckgo = searxng_fallback_to_duckduckgo

    async def _search_domain(
        self,
        query: str,
        domain: str,
        backend: str,
        max_results: int,
        request_id: str,
    ) -> tuple[list[dict[str, Any]], bool]:
        site_query = f"site:{domain} {query}"
        logger.info(
            "calling legal authority web search",
            request_id=request_id,
            source=backend,
            domain=domain,
            query=truncate(site_query, 200),
            limit=max_results,
        )
        start = time.perf_counter()
        try:
            raw = await asyncio.wait_for(
                asyncio.to_thread(_duckduckgo_search_sync, site_query, max_results, self._call_timeout),
                timeout=self._call_timeout,
            )
            duration_ms = int((time.perf_counter() - start) * 1000)
            hits = [
                hit
                for idx, item in enumerate(raw)
                if isinstance(item, dict)
                for hit in [_normalize_hit(item, domain, backend, idx)]
                if hit is not None
            ]
            logger.info(
                "legal authority web search responded",
                request_id=request_id,
                source=backend,
                count=len(hits),
                duration_ms=duration_ms,
            )
            return hits, False
        except asyncio.TimeoutError:
            duration_ms = int((time.perf_counter() - start) * 1000)
            logger.warning(
                "legal authority web search timeout",
                request_id=request_id,
                source=backend,
                domain=domain,
                duration_ms=duration_ms,
                action="skipped_source",
            )
            return [], True
        except Exception as exc:
            duration_ms = int((time.perf_counter() - start) * 1000)
            logger.error(
                "legal authority web search failed",
                request_id=request_id,
                source=backend,
                domain=domain,
                error=type(exc).__name__,
                message=str(exc),
                duration_ms=duration_ms,
                exc_info=True,
            )
            return [], True

    async def _search_domain_premium(
        self,
        query: str,
        domain: str,
        backend: str,
        max_results: int,
        request_id: str,
    ) -> tuple[list[dict[str, Any]], bool]:
        """Site-restricted search using SearXNG (free, self-hosted)."""
        site_query = f"site:{domain} {query}"
        if self._searxng_base_url:
            raw, degraded = await searxng_search(
                site_query,
                base_url=self._searxng_base_url,
                max_results=max_results,
                http_client=self._http_client,
                timeout=self._call_timeout,
            )
            hits = [
                hit
                for idx, item in enumerate(raw)
                if isinstance(item, dict)
                for hit in [_normalize_hit(item, domain, "searxng", idx)]
                if hit is not None
            ]
            if hits:
                return hits, degraded
            # Do NOT fall back to Jina Search per domain — that fans out into
            # many heavy page-fetching calls and can take minutes. Jina Search
            # is reserved for a single general-web fallback in WebSearchClient.
            if not self._searxng_fallback_to_duckduckgo:
                return [], True
            logger.info(
                "searxng empty — falling back to direct DDG",
                request_id=request_id,
                domain=domain,
            )
        return await self._search_domain(query, domain, backend, max_results, request_id)

    def _merge(
        self,
        merged: dict[str, dict[str, Any]],
        gathered: list[tuple[list[dict[str, Any]], bool]],
    ) -> bool:
        """Merge gathered domain results into `merged`, return True if any degraded."""
        degraded = False
        for hits, domain_degraded in gathered:
            if domain_degraded:
                degraded = True
            for hit in hits:
                url = hit["url"]
                existing = merged.get(url)
                if existing is None or hit["score"] > existing["score"]:
                    merged[url] = hit
        return degraded

    async def _run_tier(
        self,
        *,
        query: str,
        max_results: int,
        request_id: str,
        domains: tuple[tuple[str, str], ...],
        max_expansions: int,
        merged: dict[str, dict[str, Any]],
    ) -> bool:
        """Search a domain tier; return True if any source degraded."""
        if not domains:
            return False
        per_domain = max(3, (max_results + len(domains) - 1) // len(domains))
        queries = _expand_queries(query, max_expansions)
        tasks = [
            self._search_domain_premium(q, domain, backend, per_domain, request_id)
            for q in queries
            for domain, backend in domains
        ]
        raw: list[tuple[list[dict[str, Any]], bool]] = await asyncio.gather(*tasks)
        return self._merge(merged, raw)

    async def _run_search(
        self,
        query: str,
        max_results: int,
        request_id: str,
    ) -> tuple[list[dict[str, Any]], bool]:
        """Inner search logic (no global timeout wrapper here)."""
        merged: dict[str, dict[str, Any]] = {}
        degraded = False

        # ── IndianKanoon API (primary — when key is set, runs first) ──────────
        if self._indiankanoon_api_key:
            ik_results, ik_degraded = await _indiankanoon_api_search(
                query,
                api_key=self._indiankanoon_api_key,
                max_results=max_results,
                http_client=self._http_client,
                timeout=self._call_timeout,
            )
            degraded = degraded or ik_degraded
            for hit in ik_results:
                if not is_restricted_domain(hit.get("url", "")):
                    merged[hit["url"]] = hit
            logger.info(
                "indiankanoon api complete",
                request_id=request_id,
                unique_hits=len(merged),
            )

        # ── Escalation ladder: each tier only runs if every earlier tier (and
        # the IndianKanoon API above) came back completely empty. Running all
        # tiers in parallel unconditionally fired ~18+ site: queries per
        # request; with several requests in flight the upstream engines
        # CAPTCHA-suspend this IP and EVERY search returns 0 for minutes.
        # Gating keeps the common (tier-0 succeeds) path fast while still
        # guaranteeing every configured trusted source is tried before the
        # caller gives up and falls back to an LLM-only answer.
        tier0_merged: dict[str, dict[str, Any]] = {}
        tier1_merged: dict[str, dict[str, Any]] = {}
        tier2_merged: dict[str, dict[str, Any]] = {}

        tier0_deg = await self._run_tier(
            query=query,
            max_results=max_results,
            request_id=request_id,
            domains=TIER0_OFFICIAL_DOMAINS,
            max_expansions=_MAX_TIER0_EXPANSIONS,
            merged=tier0_merged,
        )
        degraded = degraded or tier0_deg

        if not tier0_merged and not merged:
            tier1_deg = await self._run_tier(
                query=query,
                max_results=max_results,
                request_id=request_id,
                domains=TIER1_TRUSTED_PUBLISHER_DOMAINS,
                max_expansions=_MAX_TIER1_EXPANSIONS,
                merged=tier1_merged,
            )
            degraded = degraded or tier1_deg

        if not tier0_merged and not tier1_merged and not merged:
            tier2_deg = await self._run_tier(
                query=query,
                max_results=max_results,
                request_id=request_id,
                domains=TIER2_DOMAINS,
                max_expansions=_MAX_TIER2_EXPANSIONS,
                merged=tier2_merged,
            )
            degraded = degraded or tier2_deg
            if tier2_merged:
                logger.info(
                    "tier-2 escalation found hits after tier-0/1 empty",
                    request_id=request_id,
                    unique_hits=len(tier2_merged),
                )

        for url, hit in {**tier0_merged, **tier1_merged, **tier2_merged}.items():
            existing = merged.get(url)
            if existing is None or hit["score"] > existing["score"]:
                merged[url] = hit

        logger.info(
            "legal authority escalation ladder complete",
            request_id=request_id,
            unique_hits=len(merged),
            degraded=degraded,
        )
        ranked = sorted(merged.values(), key=lambda x: x["score"], reverse=True)
        return ranked[:max_results], degraded

    async def search(
        self,
        query: str,
        max_results: int,
        request_id: str = "-",
    ) -> tuple[list[dict[str, Any]], bool]:
        """Search primary Indian legal domains with a global wall-clock budget.

        Returns (results, degraded).
        """
        if not query.strip():
            return [], False

        if "site:" in query:
            # The caller already targeted a specific domain — prefixing our own
            # site: filters would produce impossible double-site queries, and
            # the web source handles the query as-is.
            return [], False

        try:
            return await asyncio.wait_for(
                self._run_search(query, max_results, request_id),
                timeout=self._global_timeout,
            )
        except asyncio.TimeoutError:
            logger.warning(
                "legal authority search hit global timeout",
                request_id=request_id,
                global_timeout=self._global_timeout,
                action="returning_empty",
            )
            return [], True
