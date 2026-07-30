"""Remove temporary inline contract index after successful review."""

from __future__ import annotations

from typing import Any

from legal_ai_platform.mcp.base_client import MCPClientError
from legal_ai_platform.mcp.document_client import DocumentMCPClient
from legal_ai_platform.models.agent import AgentRequest

INLINE_CONTRACT_REF_PREFIX = "query-review-"


def inline_contract_ref(thread_id: str | None) -> str:
    """Registry ref used by review graph inline ingest."""
    return f"{INLINE_CONTRACT_REF_PREFIX}{thread_id or 'inline'}"


def persist_flag(request: AgentRequest) -> bool:
    """True when client asked to keep temp ingest (skip post-review cleanup)."""
    if request.persist is not None:
        return bool(request.persist)
    ctx = request.context or {}
    if "persist" in ctx:
        return bool(ctx["persist"])
    return False


def should_cleanup_inline_contract(request: AgentRequest) -> bool:
    """True when review used pasted text only (H3 path), not a pre-existing document id."""
    context = request.effective_context()
    has_text = bool(str(request.contract_text or context.get("contract_text") or "").strip())
    has_id = bool(str(request.contract_document_id or context.get("contract_document_id") or "").strip())
    return has_text and not has_id and not persist_flag(request)


def _is_absent_delete_error(exc: BaseException) -> bool:
    """True when the server (or an older build) reports the ref is already gone."""
    text = str(exc).lower()
    return (
        "404" in text
        or "not found" in text
        or "already_absent" in text
    )


async def cleanup_inline_contract(
    *,
    tenant_id: str,
    thread_id: str | None,
    client: DocumentMCPClient,
) -> dict[str, Any]:
    """Delete temp contract registry + chunks via existing delete_policy endpoint.

    Idempotent: missing refs count as cleaned (already absent).
    """
    ref = inline_contract_ref(thread_id)
    if not ref.startswith(INLINE_CONTRACT_REF_PREFIX):
        return {
            "contract_cleaned_up": False,
            "contract_ref": ref,
            "error": "ref does not match inline contract prefix",
        }
    try:
        result = await client.delete_policy(tenant_id, ref)
        doc_id = getattr(result, "document_id", None)
        already_absent = bool(getattr(result, "already_absent", False))
        return {
            "contract_cleaned_up": True,
            "contract_ref": ref,
            "document_id": str(doc_id) if doc_id is not None else None,
            "already_absent": already_absent,
        }
    except (MCPClientError, Exception) as exc:  # noqa: BLE001
        if _is_absent_delete_error(exc):
            # Older document-mcp builds returned HTTP 404 for missing refs.
            return {
                "contract_cleaned_up": True,
                "contract_ref": ref,
                "document_id": None,
                "already_absent": True,
            }
        return {
            "contract_cleaned_up": False,
            "contract_ref": ref,
            "error": str(exc)[:300],
        }
