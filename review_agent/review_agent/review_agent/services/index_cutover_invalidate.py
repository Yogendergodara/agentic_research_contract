"""Local in-process cache invalidation after index cutover (IDX-R1)."""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)


def invalidate_local_caches_after_index_cutover(tenant_id: str) -> None:
    """Flush routing + MCP search caches in this worker after activate/rollback/sync.

    Does not reach other workers — cutover runbook still requires rolling restart
    or per-worker invalidate for multi-process deployments.
    """
    from review_agent.services.mcp_search_cache import clear_mcp_search_cache
    from review_agent.services.routing_cache import invalidate_routing_cache_for_tenant

    invalidate_routing_cache_for_tenant(tenant_id)
    clear_mcp_search_cache()
    logger.info(
        "index_cutover_local_invalidate tenant_id=%s "
        "(routing + mcp search); restart other workers if multi-process",
        tenant_id,
    )
