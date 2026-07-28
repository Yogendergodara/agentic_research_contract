"""Generation-aware in-process routing cache (P0-5 / IDX-R1)."""

from __future__ import annotations

import hashlib
import logging
import time
from collections import OrderedDict
from dataclasses import dataclass

from review_agent.clients.document_client import DocumentMCPClient
from review_agent.config import ReviewSettings, get_settings
from review_agent.schemas.obligation import ContractObligation
from review_agent.schemas.routing_plan import ObligationRoutingPlan
from review_agent.services.catalog_registry import CatalogEntry, load_catalog_entries

logger = logging.getLogger(__name__)


@dataclass
class TenantCatalogSnapshot:
    tenant_id: str
    catalog_version: str
    index_generation: int | None
    entries: list[CatalogEntry]
    doc_id_set: set[str]
    loaded_at: float


_catalog_cache: dict[str, TenantCatalogSnapshot] = {}
_plan_cache: OrderedDict[str, ObligationRoutingPlan] = OrderedDict()
_catalog_cache_active_key_hits: int = 0


def _catalog_snapshot_hash(
    entries: list[CatalogEntry],
    *,
    index_generation: int | None,
) -> str:
    parts = sorted(
        f"{entry.document_id}:{entry.policy_ref}:{entry.title}" for entry in entries
    )
    digest = hashlib.sha256(
        f"{index_generation}|{'|'.join(parts)}".encode("utf-8")
    ).hexdigest()[:16]
    return digest


def _catalog_cache_key(tenant_id: str, index_generation: int | None) -> str:
    if index_generation is None:
        # Bare "active" identity is forbidden on acceptance paths; callers must
        # resolve concrete generation before caching. Kept only for legacy keys.
        return f"{tenant_id}|active"
    return f"{tenant_id}|{index_generation}"


def require_concrete_index_generation(index_generation: int | None) -> int:
    """Fail closed when a concrete generation pin is required."""
    if index_generation is None:
        raise ValueError(
            "concrete index_generation required (bare active/None identity forbidden)"
        )
    return int(index_generation)


def catalog_cache_active_key_hits() -> int:
    """Ops counter: legacy tenant|active cache key uses (should be 0 after IDX-R1)."""
    return _catalog_cache_active_key_hits


def reset_catalog_cache_active_key_hits() -> None:
    global _catalog_cache_active_key_hits
    _catalog_cache_active_key_hits = 0


def _record_active_key_hit() -> None:
    global _catalog_cache_active_key_hits
    _catalog_cache_active_key_hits += 1
    try:
        from review_agent.observability import metrics

        metrics.record_routing_catalog_active_key_hit()
    except Exception:  # noqa: BLE001
        pass


def clear_routing_cache() -> None:
    _catalog_cache.clear()
    _plan_cache.clear()


def invalidate_routing_cache_for_tenant(tenant_id: str) -> None:
    doomed = [key for key in _catalog_cache if key.startswith(f"{tenant_id}|")]
    for key in doomed:
        _catalog_cache.pop(key, None)
    doomed_plans = [key for key in _plan_cache if key.startswith(f"{tenant_id}|")]
    for key in doomed_plans:
        _plan_cache.pop(key, None)


def simulate_worker_cache_namespace(namespace: str) -> dict[str, TenantCatalogSnapshot]:
    """Test helper: isolated catalog cache dict simulating another worker process."""
    _ = namespace
    return {}


async def resolve_concrete_catalog_generation(
    client: DocumentMCPClient,
    tenant_id: str,
    *,
    index_generation: int | None = None,
) -> int:
    """Pin → preferred arg → active gen id from MCP. Never returns None."""
    from review_agent.services.review_index_pin import pinned_index_generation

    pinned = pinned_index_generation()
    if pinned is not None:
        return int(pinned)
    if index_generation is not None:
        return int(index_generation)
    state = await client.get_index_state(tenant_id)
    return int(state.active_index_generation)


async def get_catalog_snapshot(
    client: DocumentMCPClient,
    tenant_id: str,
    *,
    settings: ReviewSettings | None = None,
    index_generation: int | None = None,
    require_concrete_generation: bool = False,
    cache_store: dict[str, TenantCatalogSnapshot] | None = None,
) -> TenantCatalogSnapshot:
    cfg = settings or get_settings()
    resolved: int | None = index_generation

    if cfg.routing_catalog_require_concrete_generation or require_concrete_generation:
        # IDX-R1: pin-or-resolve concrete int; never cache as tenant|active.
        resolved = await resolve_concrete_catalog_generation(
            client,
            tenant_id,
            index_generation=index_generation,
        )
        if require_concrete_generation:
            resolved = require_concrete_index_generation(resolved)
    elif index_generation is None:
        _record_active_key_hit()
        logger.warning(
            "routing catalog cache using legacy tenant|active key tenant_id=%s "
            "(ROUTING_CATALOG_REQUIRE_CONCRETE_GENERATION=false kill-switch; "
            "remove within 14 days — IDX-R1)",
            tenant_id,
        )

    now = time.monotonic()
    cache_key = _catalog_cache_key(tenant_id, resolved)
    store = cache_store if cache_store is not None else _catalog_cache
    cached = store.get(cache_key)
    if (
        cfg.routing_cache_enabled
        and cached is not None
        and cached.index_generation == resolved
        and (now - cached.loaded_at) < cfg.routing_cache_ttl_seconds
    ):
        return cached

    entries = await load_catalog_entries(
        client,
        tenant_id,
        use_cache=False,
        index_generation=resolved,
    )
    version = _catalog_snapshot_hash(entries, index_generation=resolved)
    if (
        cached is not None
        and cached.catalog_version == version
        and cached.index_generation == resolved
        and cfg.routing_cache_enabled
    ):
        cached.loaded_at = now
        return cached

    snapshot = TenantCatalogSnapshot(
        tenant_id=tenant_id,
        catalog_version=version,
        index_generation=resolved,
        entries=entries,
        doc_id_set={entry.document_id for entry in entries},
        loaded_at=now,
    )
    if cfg.routing_cache_enabled:
        store[cache_key] = snapshot
    return snapshot


def plan_cache_key(
    *,
    tenant_id: str,
    catalog_version: str,
    obligation: ContractObligation,
    index_generation: int | None = None,
) -> str:
    payload = (
        f"{tenant_id}|{index_generation}|{catalog_version}|"
        f"{obligation.text}|{obligation.obligation_type}"
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def get_cached_plan(key: str, settings: ReviewSettings | None = None) -> ObligationRoutingPlan | None:
    cfg = settings or get_settings()
    if not cfg.routing_cache_enabled:
        return None
    return _plan_cache.get(key)


def set_cached_plan(
    key: str,
    plan: ObligationRoutingPlan,
    *,
    settings: ReviewSettings | None = None,
) -> None:
    cfg = settings or get_settings()
    if not cfg.routing_cache_enabled:
        return
    _plan_cache[key] = plan
    _plan_cache.move_to_end(key)
    while len(_plan_cache) > cfg.routing_plan_cache_max_entries:
        _plan_cache.popitem(last=False)
