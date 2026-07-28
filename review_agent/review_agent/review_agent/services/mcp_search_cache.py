"""Review-scoped MCP policy search dedup cache (P0-5)."""

from __future__ import annotations

import hashlib
import json
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from document_core.schemas.chunk import RetrievalHit, SearchRequest

_review_cache: ContextVar["ReviewSearchCache | None"] = ContextVar(
    "review_mcp_search_cache",
    default=None,
)


@dataclass
class ReviewSearchCache:
    review_id: str
    index_generation: int | None = None
    index_fingerprint_hash: str = ""
    catalog_snapshot_hash: str = ""
    store: dict[str, list[RetrievalHit]] = field(default_factory=dict)
    hits: int = 0
    misses: int = 0


def bind_review_search_cache(
    *,
    review_id: str,
    index_generation: int | None = None,
    index_fingerprint_hash: str = "",
    catalog_snapshot_hash: str = "",
) -> ReviewSearchCache:
    cache = ReviewSearchCache(
        review_id=review_id,
        index_generation=index_generation,
        index_fingerprint_hash=index_fingerprint_hash,
        catalog_snapshot_hash=catalog_snapshot_hash,
    )
    _review_cache.set(cache)
    return cache


def clear_mcp_search_cache() -> None:
    cache = _review_cache.get()
    if cache is not None:
        cache.store.clear()
        cache.hits = 0
        cache.misses = 0
    _review_cache.set(None)


def current_review_search_cache() -> ReviewSearchCache | None:
    return _review_cache.get()


def make_search_cache_key(
    endpoint: str,
    request: SearchRequest,
    *,
    categories: list[str] | None = None,
) -> str:
    cache = current_review_search_cache()
    doc_ids = sorted(str(doc_id) for doc_id in (request.document_ids or []))
    payload: dict[str, Any] = {
        "endpoint": endpoint,
        "tenant_id": request.tenant_id,
        "query": " ".join(request.query.strip().lower().split()),
        "document_ids": doc_ids,
        "top_k": request.top_k,
        "contract_type": request.contract_type,
        "policy_type": request.policy_type,
        "categories": sorted(categories or []),
        "expected_index_generation": (
            request.expected_index_generation
            if request.expected_index_generation is not None
            else (cache.index_generation if cache else None)
        ),
        "index_fingerprint_hash": cache.index_fingerprint_hash if cache else "",
        "catalog_snapshot_hash": cache.catalog_snapshot_hash if cache else "",
        "review_id": cache.review_id if cache else "",
        "expanded_category_mode": bool(
            (request.metadata or {}).get("use_categories_expanded")
        ),
    }
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def get_cached_hits(key: str) -> list[RetrievalHit] | None:
    cache = current_review_search_cache()
    if cache is None:
        return None
    hits = cache.store.get(key)
    if hits is None:
        return None
    cache.hits += 1
    return [hit.model_copy(deep=True) for hit in hits]


def set_cached_hits(key: str, hits: list[RetrievalHit]) -> None:
    cache = current_review_search_cache()
    if cache is None:
        # Fail closed for cross-review isolation: do not create a shared process cache.
        return
    cache.misses += 1
    cache.store[key] = [hit.model_copy(deep=True) for hit in hits]


def cache_stats() -> dict[str, int | float]:
    cache = current_review_search_cache()
    hits = cache.hits if cache else 0
    misses = cache.misses if cache else 0
    total = hits + misses
    rate = round(hits / total, 3) if total else 0.0
    return {
        "mcp_cache_hits": hits,
        "mcp_cache_misses": misses,
        "mcp_cache_hit_rate": rate,
    }
