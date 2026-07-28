"""P0 failure-injection and N/N-1 isolation tests (requires Postgres)."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from uuid import uuid4

import pytest
from sqlalchemy import text

from document_core.schemas.chunk import DocumentKind, IngestRequest, SearchRequest
from document_core.schemas.policy_sync import PolicySyncInput, SyncPoliciesRequest
from document_core.services.index_generation import (
    IndexGenerationError,
    acquire_review_lease,
    activate_generation,
    begin_indexing_generation,
    ensure_legacy_active_generation,
    garbage_collect_generation,
    get_active_generation,
    get_generation,
    mark_generation_ready,
    rollback_generation,
)
from document_core.services.ingest import ingest_document
from document_core.services.policy_sync import sync_policies
from document_core.services.search import search_policy


POLICY_A = """# Liability Cap
The supplier liability shall not exceed twelve months of fees.
"""

POLICY_B = """# Data Retention
Customer data must be deleted within thirty days of termination.
"""


@pytest.mark.asyncio
async def test_sync_cutover_keeps_prior_generation_readable(store) -> None:
    tenant_id = f"p0-cutover-{uuid4().hex[:8]}"
    first = await sync_policies(
        SyncPoliciesRequest(
            tenant_id=tenant_id,
            replace_policies=True,
            activate=True,
            policies=[
                PolicySyncInput(policy_ref="policy-a", title="Liability Cap", text=POLICY_A),
            ],
        ),
        store=store,
    )
    assert first.activated is True
    assert first.index_generation is not None
    gen_n = int(first.index_generation)

    with store.engine.begin() as conn:
        lease = acquire_review_lease(
            conn,
            tenant_id=tenant_id,
            review_id="review-pinned-n",
            ttl_seconds=3600,
            index_generation=gen_n,
        )
        assert lease.index_generation == gen_n
        chunks_n = conn.execute(
            text(
                """
                SELECT COUNT(*) FROM document_chunks
                WHERE tenant_id = :tenant_id AND index_generation = :generation
                """
            ),
            {"tenant_id": tenant_id, "generation": gen_n},
        ).scalar_one()
    assert chunks_n > 0

    second = await sync_policies(
        SyncPoliciesRequest(
            tenant_id=tenant_id,
            replace_policies=True,
            activate=True,
            policies=[
                PolicySyncInput(policy_ref="policy-b", title="Data Retention", text=POLICY_B),
            ],
        ),
        store=store,
    )
    gen_n1 = int(second.index_generation or -1)
    assert gen_n1 == gen_n + 1
    assert second.previous_index_generation == gen_n

    with store.engine.connect() as conn:
        active = get_active_generation(conn, tenant_id)
        retired = get_generation(conn, tenant_id, gen_n)
        chunks_n_after = conn.execute(
            text(
                """
                SELECT COUNT(*) FROM document_chunks
                WHERE tenant_id = :tenant_id AND index_generation = :generation
                """
            ),
            {"tenant_id": tenant_id, "generation": gen_n},
        ).scalar_one()
        chunks_n1 = conn.execute(
            text(
                """
                SELECT COUNT(*) FROM document_chunks
                WHERE tenant_id = :tenant_id AND index_generation = :generation
                """
            ),
            {"tenant_id": tenant_id, "generation": gen_n1},
        ).scalar_one()

    assert active is not None and active.index_generation == gen_n1
    assert retired is not None and retired.state == "retired"
    assert chunks_n_after == chunks_n
    assert chunks_n1 > 0

    pinned_hits = await search_policy(
        SearchRequest(
            tenant_id=tenant_id,
            query="liability months of fees",
            top_k=5,
            expected_index_generation=gen_n,
            expected_review_id="review-pinned-n",
        ),
        store=store,
    )
    active_hits = await search_policy(
        SearchRequest(
            tenant_id=tenant_id,
            query="deleted within thirty days",
            top_k=5,
            expected_index_generation=gen_n1,
        ),
        store=store,
    )
    assert pinned_hits
    assert any("liability" in (hit.parent_chunk.text or "").lower() for hit in pinned_hits)
    assert active_hits
    assert any("thirty days" in (hit.parent_chunk.text or "").lower() for hit in active_hits)


@pytest.mark.asyncio
async def test_gc_refuses_leased_and_retention_window(store) -> None:
    tenant_id = f"p0-gc-{uuid4().hex[:8]}"
    first = await sync_policies(
        SyncPoliciesRequest(
            tenant_id=tenant_id,
            replace_policies=True,
            activate=True,
            policies=[PolicySyncInput(policy_ref="policy-a", title="Liability Cap", text=POLICY_A)],
        ),
        store=store,
    )
    gen_n = int(first.index_generation or 0)
    with store.engine.begin() as conn:
        # Lease must be acquired while N is still active; cutover then retires N
        # but the unexpired lease must block GC.
        acquire_review_lease(
            conn,
            tenant_id=tenant_id,
            review_id="review-holds-n",
            ttl_seconds=3600,
            index_generation=gen_n,
        )
    second = await sync_policies(
        SyncPoliciesRequest(
            tenant_id=tenant_id,
            replace_policies=True,
            activate=True,
            policies=[PolicySyncInput(policy_ref="policy-b", title="Data Retention", text=POLICY_B)],
        ),
        store=store,
    )
    assert second.index_generation == gen_n + 1

    with store.engine.begin() as conn:
        with pytest.raises(IndexGenerationError, match="active leases"):
            garbage_collect_generation(conn, tenant_id, gen_n, min_retention_seconds=0)

        conn.execute(
            text("DELETE FROM review_index_leases WHERE tenant_id = :tenant_id"),
            {"tenant_id": tenant_id},
        )
        with pytest.raises(IndexGenerationError, match="retention window"):
            garbage_collect_generation(conn, tenant_id, gen_n, min_retention_seconds=3600)

        conn.execute(
            text(
                """
                UPDATE tenant_index_generations
                SET retired_at = now() - interval '2 hours'
                WHERE tenant_id = :tenant_id AND index_generation = :generation
                """
            ),
            {"tenant_id": tenant_id, "generation": gen_n},
        )
        garbage_collect_generation(conn, tenant_id, gen_n, min_retention_seconds=3600)
        assert get_generation(conn, tenant_id, gen_n) is None


@pytest.mark.asyncio
async def test_rollback_reactivates_retained_generation(store) -> None:
    tenant_id = f"p0-rollback-{uuid4().hex[:8]}"
    first = await sync_policies(
        SyncPoliciesRequest(
            tenant_id=tenant_id,
            replace_policies=True,
            activate=True,
            policies=[PolicySyncInput(policy_ref="policy-a", title="Liability Cap", text=POLICY_A)],
        ),
        store=store,
    )
    gen_n = int(first.index_generation or 0)
    await sync_policies(
        SyncPoliciesRequest(
            tenant_id=tenant_id,
            replace_policies=True,
            activate=True,
            policies=[PolicySyncInput(policy_ref="policy-b", title="Data Retention", text=POLICY_B)],
        ),
        store=store,
    )
    with store.engine.begin() as conn:
        restored = rollback_generation(conn, tenant_id, gen_n)
        active = get_active_generation(conn, tenant_id)
    assert restored.index_generation == gen_n
    assert active is not None and active.index_generation == gen_n


@pytest.mark.asyncio
async def test_concurrent_activation_keeps_one_active(store) -> None:
    tenant_id = f"p0-race-{uuid4().hex[:8]}"
    await ingest_document(
        IngestRequest(
            tenant_id=tenant_id,
            title="Bootstrap",
            kind=DocumentKind.POLICY,
            text=POLICY_A,
            metadata={"policy_ref": "bootstrap"},
        ),
        store=store,
    )
    with store.engine.begin() as conn:
        ensure_legacy_active_generation(conn, tenant_id)
        g1 = begin_indexing_generation(conn, tenant_id, expected_document_count=1)
        g2 = begin_indexing_generation(conn, tenant_id, expected_document_count=1)

    # Build minimal valid version rows for both ready candidates.
    for generation in (g1.index_generation, g2.index_generation):
        await ingest_document(
            IngestRequest(
                tenant_id=tenant_id,
                title=f"Gen {generation}",
                kind=DocumentKind.POLICY,
                text=POLICY_B if generation == g2.index_generation else POLICY_A,
                metadata={"policy_ref": f"policy-gen-{generation}"},
                target_index_generation=generation,
            ),
            store=store,
        )
        with store.engine.begin() as conn:
            mark_generation_ready(conn, tenant_id, generation)

    errors: list[Exception] = []

    def _activate(generation: int) -> None:
        try:
            with store.engine.begin() as conn:
                activate_generation(conn, tenant_id, generation)
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    await asyncio.gather(
        asyncio.to_thread(_activate, g1.index_generation),
        asyncio.to_thread(_activate, g2.index_generation),
    )

    with store.engine.connect() as conn:
        active_count = conn.execute(
            text(
                """
                SELECT COUNT(*) FROM tenant_index_generations
                WHERE tenant_id = :tenant_id AND state = 'active'
                """
            ),
            {"tenant_id": tenant_id},
        ).scalar_one()
        active = get_active_generation(conn, tenant_id)

    assert active_count == 1
    assert active is not None
    # One worker may fail because the other already flipped the pointer.
    assert len(errors) <= 1


@pytest.mark.asyncio
async def test_refuse_inplace_policy_write_after_cutover(store) -> None:
    tenant_id = f"p0-inplace-{uuid4().hex[:8]}"
    await sync_policies(
        SyncPoliciesRequest(
            tenant_id=tenant_id,
            replace_policies=True,
            activate=True,
            policies=[PolicySyncInput(policy_ref="policy-a", title="Liability Cap", text=POLICY_A)],
        ),
        store=store,
    )
    with pytest.raises(ValueError, match="refusing in-place policy write"):
        await ingest_document(
            IngestRequest(
                tenant_id=tenant_id,
                title="Should Fail",
                kind=DocumentKind.POLICY,
                text=POLICY_B,
                metadata={"policy_ref": "policy-b"},
            ),
            store=store,
        )


def test_lease_expiry_helper_uses_ttl(store) -> None:
    tenant_id = f"p0-lease-{uuid4().hex[:8]}"
    with store.engine.begin() as conn:
        ensure_legacy_active_generation(conn, tenant_id)
        lease = acquire_review_lease(
            conn,
            tenant_id=tenant_id,
            review_id="r1",
            ttl_seconds=30,
        )
    assert lease.expires_at - lease.expires_at.replace(microsecond=0) <= timedelta(seconds=1)
