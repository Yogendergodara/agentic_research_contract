"""Counsel highlights graph node (Feature 5)."""

from __future__ import annotations

from typing import Any

from review_agent.clients.document_client import DocumentMCPClient
from review_agent.config import get_settings
from review_agent.errors import LLMUnavailableError
from review_agent.models.llm_gateway import _is_rate_limit_error
from review_agent.services.counsel_highlights_llm import run_counsel_highlights
from review_agent.state.review_state import ReviewState


async def counsel_highlights_node(
    state: ReviewState,
    client: DocumentMCPClient,
) -> dict[str, Any]:
    _ = client
    settings = get_settings()
    if not settings.counsel_highlights_enabled:
        return {
            "counsel_highlights": [],
            "counsel_highlights_status": "skipped",
            "counsel_highlights_stats": {"skipped": True},
        }

    try:
        items, status, stats, warnings = await run_counsel_highlights(state, settings=settings)
    except Exception as exc:
        if isinstance(exc, LLMUnavailableError) or _is_rate_limit_error(exc):
            raise
        return {
            "counsel_highlights": [],
            "counsel_highlights_status": "unavailable",
            "counsel_highlights_stats": {"llm_error": str(exc)[:200], "llm_soft_fail": True},
            "warnings": [f"counsel_highlights unavailable: {exc}"],
        }

    payload = [item.model_dump(mode="json") for item in items]
    updates: dict[str, Any] = {
        "counsel_highlights": payload,
        "counsel_highlights_status": status,
        "counsel_highlights_stats": stats,
    }
    if warnings:
        updates["warnings"] = warnings
    return updates
