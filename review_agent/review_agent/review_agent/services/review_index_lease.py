"""Heartbeat supervision for a pinned review index lease."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable
from typing import TypeVar

from review_agent.clients.document_client import DocumentMCPClient

T = TypeVar("T")


async def run_with_index_lease_heartbeat(
    operation: Awaitable[T],
    *,
    client: DocumentMCPClient,
    tenant_id: str,
    review_id: str,
    ttl_seconds: int,
    heartbeat_interval_seconds: float | None = None,
) -> T:
    """Run an operation while renewing its lease; heartbeat failure cancels it."""
    stop = asyncio.Event()
    interval = (
        float(heartbeat_interval_seconds)
        if heartbeat_interval_seconds is not None
        else max(10.0, min(float(ttl_seconds) / 3.0, 300.0))
    )

    async def heartbeat() -> None:
        while True:
            try:
                await asyncio.wait_for(stop.wait(), timeout=interval)
                return
            except asyncio.TimeoutError:
                await client.heartbeat_index_lease(
                    tenant_id=tenant_id,
                    review_id=review_id,
                    ttl_seconds=ttl_seconds,
                )

    operation_task = asyncio.create_task(operation)
    heartbeat_task = asyncio.create_task(heartbeat())
    try:
        done, _ = await asyncio.wait(
            {operation_task, heartbeat_task},
            return_when=asyncio.FIRST_COMPLETED,
        )
        if heartbeat_task in done:
            error = heartbeat_task.exception()
            if error is not None:
                operation_task.cancel()
                await asyncio.gather(operation_task, return_exceptions=True)
                raise RuntimeError("index lease heartbeat failed") from error
        return await operation_task
    finally:
        stop.set()
        if not heartbeat_task.done():
            heartbeat_task.cancel()
        await asyncio.gather(heartbeat_task, return_exceptions=True)
