"""Lease heartbeat supervisor fail-closed behavior."""

from __future__ import annotations

import asyncio

import pytest

from review_agent.services.review_index_lease import run_with_index_lease_heartbeat


class _FakeClient:
    def __init__(self, *, fail_after: int = 0) -> None:
        self.calls = 0
        self.fail_after = fail_after

    async def heartbeat_index_lease(self, **kwargs):  # noqa: ANN003
        self.calls += 1
        if self.fail_after and self.calls >= self.fail_after:
            raise RuntimeError("heartbeat boom")
        return {"ok": True}


@pytest.mark.asyncio
async def test_heartbeat_failure_cancels_operation() -> None:
    client = _FakeClient(fail_after=1)
    started = asyncio.Event()

    async def long_op() -> str:
        started.set()
        await asyncio.sleep(5)
        return "done"

    with pytest.raises(RuntimeError, match="index lease heartbeat failed"):
        await run_with_index_lease_heartbeat(
            long_op(),
            client=client,  # type: ignore[arg-type]
            tenant_id="t1",
            review_id="r1",
            ttl_seconds=30,
            heartbeat_interval_seconds=0.05,
        )
    assert started.is_set()
    assert client.calls >= 1


@pytest.mark.asyncio
async def test_successful_operation_stops_heartbeat() -> None:
    client = _FakeClient()

    async def quick_op() -> str:
        await asyncio.sleep(0.05)
        return "ok"

    result = await run_with_index_lease_heartbeat(
        quick_op(),
        client=client,  # type: ignore[arg-type]
        tenant_id="t1",
        review_id="r1",
        ttl_seconds=3600,
    )
    assert result == "ok"
