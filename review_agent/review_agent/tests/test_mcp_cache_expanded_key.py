"""MCP search cache key includes expanded mode + generation (Phase A)."""

from __future__ import annotations

from document_core.schemas.chunk import DocumentKind, SearchRequest
from review_agent.services.mcp_search_cache import (
    bind_review_search_cache,
    clear_mcp_search_cache,
    make_search_cache_key,
)


def test_mcp_cache_key_includes_use_expanded_and_generation() -> None:
    clear_mcp_search_cache()
    bind_review_search_cache(
        review_id="r1",
        index_generation=3,
        index_fingerprint_hash="fp",
        catalog_snapshot_hash="cat",
    )
    base = SearchRequest(
        tenant_id="t",
        query="fees",
        kind=DocumentKind.POLICY,
        top_k=10,
        expected_index_generation=3,
        metadata={"use_categories_expanded": False},
    )
    key_off = make_search_cache_key("search_policy", base, categories=["fees"])
    key_on = make_search_cache_key(
        "search_policy",
        base.model_copy(update={"metadata": {"use_categories_expanded": True}}),
        categories=["fees"],
    )
    assert key_off != key_on
    clear_mcp_search_cache()
