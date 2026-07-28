"""Multi-worker routing cache isolation (Phase A CACHE-1 simulation)."""

from __future__ import annotations

import pytest

from review_agent.services.routing_cache import (
    TenantCatalogSnapshot,
    _catalog_cache_key,
    invalidate_routing_cache_for_tenant,
    require_concrete_index_generation,
)


def test_require_concrete_generation_fail_closed() -> None:
    with pytest.raises(ValueError, match="concrete index_generation"):
        require_concrete_index_generation(None)
    assert require_concrete_index_generation(3) == 3


def test_generation_keys_isolate_workers() -> None:
    worker_a: dict[str, TenantCatalogSnapshot] = {}
    worker_b: dict[str, TenantCatalogSnapshot] = {}
    snap_n = TenantCatalogSnapshot(
        tenant_id="t1",
        catalog_version="v-n",
        index_generation=3,
        entries=[],
        doc_id_set=set(),
        loaded_at=0.0,
    )
    snap_n1 = TenantCatalogSnapshot(
        tenant_id="t1",
        catalog_version="v-n1",
        index_generation=4,
        entries=[],
        doc_id_set=set(),
        loaded_at=0.0,
    )
    worker_a[_catalog_cache_key("t1", 3)] = snap_n
    worker_b[_catalog_cache_key("t1", 4)] = snap_n1
    assert worker_a[_catalog_cache_key("t1", 3)].index_generation == 3
    assert "t1|3" not in worker_b
    assert worker_b[_catalog_cache_key("t1", 4)].index_generation == 4


def test_invalidate_tenant_clears_all_generations() -> None:
    from review_agent.services import routing_cache as rc

    rc.clear_routing_cache()
    rc._catalog_cache[_catalog_cache_key("t1", 3)] = TenantCatalogSnapshot(
        tenant_id="t1",
        catalog_version="a",
        index_generation=3,
        entries=[],
        doc_id_set=set(),
        loaded_at=0.0,
    )
    rc._catalog_cache[_catalog_cache_key("t1", 4)] = TenantCatalogSnapshot(
        tenant_id="t1",
        catalog_version="b",
        index_generation=4,
        entries=[],
        doc_id_set=set(),
        loaded_at=0.0,
    )
    invalidate_routing_cache_for_tenant("t1")
    assert not any(k.startswith("t1|") for k in rc._catalog_cache)
