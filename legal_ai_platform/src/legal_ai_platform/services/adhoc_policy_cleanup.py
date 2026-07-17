"""Delete temporary adhoc policy indexes after Case 4 review completes."""

from __future__ import annotations

from typing import Any

from legal_ai_platform.mcp.document_client import DocumentMCPClient
from legal_ai_platform.services.adhoc_ingest import ADHOC_POLICY_REF_PREFIX


async def cleanup_adhoc_policies(
    tenant_id: str,
    policy_refs: list[str],
    client: DocumentMCPClient,
) -> dict[str, Any]:
    """Delete adhoc policy registry entries + chunks.

    Only operates on refs starting with ``adhoc-policy-``; silently skips others.
    Returns ``{cleaned: [...], failed: [...]}`` — never raises.
    """
    cleaned: list[str] = []
    failed: list[dict[str, Any]] = []

    for ref in policy_refs:
        if not ref.startswith(ADHOC_POLICY_REF_PREFIX):
            # Safety guard: never delete production or inline-contract refs.
            continue
        try:
            await client.delete_policy(tenant_id, ref)
            cleaned.append(ref)
        except Exception as exc:  # noqa: BLE001
            failed.append({"ref": ref, "error": str(exc)[:300]})

    return {"cleaned": cleaned, "failed": failed}
