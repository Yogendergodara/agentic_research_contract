"""IDX-R1 cutover local invalidate."""

from __future__ import annotations

from review_agent.services import routing_cache as rc
from review_agent.services.index_cutover_invalidate import (
    invalidate_local_caches_after_index_cutover,
)
from review_agent.services.routing_cache import TenantCatalogSnapshot, _catalog_cache_key


def test_cutover_invalidate_clears_tenant_catalog() -> None:
    rc.clear_routing_cache()
    rc._catalog_cache[_catalog_cache_key("t-cut", 2)] = TenantCatalogSnapshot(
        tenant_id="t-cut",
        catalog_version="v",
        index_generation=2,
        entries=[],
        doc_id_set=set(),
        loaded_at=0.0,
    )
    invalidate_local_caches_after_index_cutover("t-cut")
    assert not any(k.startswith("t-cut|") for k in rc._catalog_cache)
