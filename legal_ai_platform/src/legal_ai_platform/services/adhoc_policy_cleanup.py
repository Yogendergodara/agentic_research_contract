"""Delete temporary adhoc policy indexes after Case 4 review completes."""

from __future__ import annotations

import asyncio
from typing import Any

from legal_ai_platform.mcp.base_client import MCPClientError
from legal_ai_platform.mcp.document_client import DocumentMCPClient
from legal_ai_platform.services.adhoc_ingest import ADHOC_POLICY_REF_PREFIX

# Bound concurrency so cleanup stays fast without stampeding document-mcp.
_DELETE_CONCURRENCY = 8


def _is_absent_delete_error(exc: BaseException) -> bool:
    text = str(exc).lower()
    return "404" in text or "not found" in text or "already_absent" in text


async def _delete_one(
    *,
    tenant_id: str,
    ref: str,
    client: DocumentMCPClient,
    semaphore: asyncio.Semaphore,
) -> tuple[str, dict[str, Any] | None]:
    """Return (ref, None) on success, or (ref, error_dict) on hard failure."""
    async with semaphore:
        try:
            await client.delete_policy(tenant_id, ref)
            return ref, None
        except (MCPClientError, Exception) as exc:  # noqa: BLE001
            if _is_absent_delete_error(exc):
                # Idempotent: already gone is a successful cleanup.
                return ref, None
            return ref, {"ref": ref, "error": str(exc)[:300]}


async def cleanup_adhoc_policies(
    tenant_id: str,
    policy_refs: list[str],
    client: DocumentMCPClient,
) -> dict[str, Any]:
    """Delete adhoc policy registry entries + chunks.

    Only operates on refs starting with ``adhoc-policy-``; silently skips others.
    Deletes run concurrently (bounded) for speed.
    Returns ``{cleaned: [...], failed: [...], skipped: [...]}`` — never raises.
    """
    cleaned: list[str] = []
    failed: list[dict[str, Any]] = []
    skipped: list[str] = []
    to_delete: list[str] = []

    for ref in policy_refs:
        if not ref.startswith(ADHOC_POLICY_REF_PREFIX):
            # Safety guard: never delete production or inline-contract refs.
            skipped.append(ref)
            continue
        to_delete.append(ref)

    if not to_delete:
        return {"cleaned": cleaned, "failed": failed, "skipped": skipped}

    semaphore = asyncio.Semaphore(_DELETE_CONCURRENCY)
    results = await asyncio.gather(
        *[
            _delete_one(
                tenant_id=tenant_id,
                ref=ref,
                client=client,
                semaphore=semaphore,
            )
            for ref in to_delete
        ]
    )
    for ref, err in results:
        if err is None:
            cleaned.append(ref)
        else:
            failed.append(err)

    return {"cleaned": cleaned, "failed": failed, "skipped": skipped}
