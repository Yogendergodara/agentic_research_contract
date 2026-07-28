"""Tests for routing cache (Phase R9 / IDX-R1)."""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest

from review_agent.config import ReviewSettings
from review_agent.schemas.obligation import ContractObligation
from review_agent.schemas.routing_plan import ObligationRoutingPlan
from review_agent.services.catalog_registry import CatalogEntry
from review_agent.services.review_index_pin import (
    ReviewIndexPin,
    bind_review_index_pin,
    clear_review_index_pin,
)
from review_agent.services.routing_cache import (
    _catalog_cache_key,
    catalog_cache_active_key_hits,
    clear_routing_cache,
    get_cached_plan,
    get_catalog_snapshot,
    plan_cache_key,
    reset_catalog_cache_active_key_hits,
    resolve_concrete_catalog_generation,
    set_cached_plan,
)


def _entry(doc_id: str, title: str) -> CatalogEntry:
    return CatalogEntry(
        document_id=doc_id,
        policy_ref=title.lower().replace(" ", "-"),
        title=title,
        aliases=[title],
        topics=[],
        summary=title,
    )


def _registry_response(policies: list | None = None):
    return type("Resp", (), {"policies": policies or []})()


@pytest.fixture(autouse=True)
def _clear_cache():
    clear_routing_cache()
    reset_catalog_cache_active_key_hits()
    clear_review_index_pin()
    yield
    clear_routing_cache()
    reset_catalog_cache_active_key_hits()
    clear_review_index_pin()


@pytest.mark.asyncio
async def test_catalog_cache_hit_on_second_load():
    client = AsyncMock()
    client.list_policy_registry.return_value = _registry_response()
    client.get_index_state.return_value = type(
        "State", (), {"active_index_generation": 7}
    )()
    settings = ReviewSettings(
        routing_cache_enabled=True,
        routing_cache_ttl_seconds=300,
        routing_catalog_require_concrete_generation=True,
    )

    first = await get_catalog_snapshot(client, "tenant-a", settings=settings)
    second = await get_catalog_snapshot(client, "tenant-a", settings=settings)

    assert first.catalog_version == second.catalog_version
    assert first.index_generation == 7
    assert _catalog_cache_key("tenant-a", 7) == "tenant-a|7"
    assert "tenant-a|active" not in _catalog_cache_key("tenant-a", 7)
    client.list_policy_registry.assert_called_once()
    assert catalog_cache_active_key_hits() == 0


@pytest.mark.asyncio
async def test_catalog_cache_isolates_n_and_n1():
    client = AsyncMock()
    client.list_policy_registry.return_value = _registry_response()
    settings = ReviewSettings(
        routing_cache_enabled=True,
        routing_cache_ttl_seconds=300,
        routing_catalog_require_concrete_generation=True,
    )
    store: dict = {}

    snap_n = await get_catalog_snapshot(
        client,
        "t1",
        settings=settings,
        index_generation=3,
        cache_store=store,
    )
    snap_n1 = await get_catalog_snapshot(
        client,
        "t1",
        settings=settings,
        index_generation=4,
        cache_store=store,
    )
    assert snap_n.index_generation == 3
    assert snap_n1.index_generation == 4
    assert "t1|3" in store
    assert "t1|4" in store
    assert "t1|active" not in store
    assert store["t1|3"] is not store["t1|4"]


@pytest.mark.asyncio
async def test_resolve_prefers_pin_over_active():
    client = AsyncMock()
    client.get_index_state.return_value = type(
        "State", (), {"active_index_generation": 99}
    )()
    bind_review_index_pin(
        ReviewIndexPin(tenant_id="t1", review_id="r1", index_generation=5)
    )
    assert await resolve_concrete_catalog_generation(client, "t1") == 5
    client.get_index_state.assert_not_called()


@pytest.mark.asyncio
async def test_legacy_active_key_hit_when_kill_switch_off():
    client = AsyncMock()
    client.list_policy_registry.return_value = _registry_response()
    settings = ReviewSettings(
        routing_cache_enabled=True,
        routing_cache_ttl_seconds=300,
        routing_catalog_require_concrete_generation=False,
    )
    snap = await get_catalog_snapshot(client, "tenant-legacy", settings=settings)
    assert snap.index_generation is None
    assert catalog_cache_active_key_hits() == 1


def test_plan_cache_roundtrip():
    settings = ReviewSettings(routing_cache_enabled=True, routing_plan_cache_max_entries=10)
    ob = ContractObligation(obligation_id="1-o0", section_id="1", text="notify incident")
    key = plan_cache_key(
        tenant_id="t1",
        catalog_version="v1",
        obligation=ob,
        index_generation=3,
    )
    plan = ObligationRoutingPlan(obligation_id=ob.obligation_id, confidence=0.9)
    set_cached_plan(key, plan, settings=settings)
    assert get_cached_plan(key, settings) == plan


def test_plan_cache_key_includes_generation():
    ob = ContractObligation(obligation_id="1-o0", section_id="1", text="notify incident")
    key_a = plan_cache_key(tenant_id="t1", catalog_version="v1", obligation=ob, index_generation=1)
    key_b = plan_cache_key(tenant_id="t1", catalog_version="v1", obligation=ob, index_generation=2)
    assert key_a != key_b


def test_plan_cache_lru_eviction():
    settings = ReviewSettings(routing_cache_enabled=True, routing_plan_cache_max_entries=2)
    ob = ContractObligation(obligation_id="1-o0", section_id="1", text="a")
    for index in range(3):
        obligation = ContractObligation(obligation_id=f"{index}-o0", section_id="1", text=f"t{index}")
        key = plan_cache_key(
            tenant_id="t1",
            catalog_version="v1",
            obligation=obligation,
            index_generation=1,
        )
        set_cached_plan(
            key,
            ObligationRoutingPlan(obligation_id=obligation.obligation_id, confidence=0.5),
            settings=settings,
        )
    assert (
        get_cached_plan(
            plan_cache_key(
                tenant_id="t1",
                catalog_version="v1",
                obligation=ob,
                index_generation=1,
            ),
            settings,
        )
        is None
    )
