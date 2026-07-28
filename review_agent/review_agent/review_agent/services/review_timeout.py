"""Wall-clock timeout resolution for run_review (Phase 2)."""

from __future__ import annotations

import json
import logging

from review_agent.config import ReviewSettings

logger = logging.getLogger(__name__)


def resolve_review_timeout_seconds(
    *,
    settings: ReviewSettings,
    tenant_id: str,
    context_seconds: float | None,
) -> float | None:
    """Resolve effective timeout: context > tenant map > env default. None = disabled."""
    base: float | None
    if settings.review_agent_timeout_seconds <= 0:
        base = None
    else:
        base = float(settings.review_agent_timeout_seconds)

    tenant_map = _load_tenant_timeout_map(settings)
    tenant_key = (tenant_id or "").strip()
    if tenant_key and tenant_key in tenant_map:
        base = float(tenant_map[tenant_key])

    if context_seconds is not None and context_seconds > 0:
        base = float(context_seconds)

    if base is None or base <= 0:
        return None

    max_cap = float(settings.review_agent_timeout_max_seconds)
    if max_cap > 0 and base > max_cap:
        logger.warning(
            "review_timeout_clamped tenant_id=%s requested=%s cap=%s",
            tenant_key or "default",
            base,
            max_cap,
        )
        return max_cap
    return base


def _load_tenant_timeout_map(settings: ReviewSettings) -> dict[str, float]:
    raw = (settings.review_timeout_by_tenant_json or "").strip()
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        logger.warning("invalid REVIEW_TIMEOUT_BY_TENANT_JSON — ignoring tenant overrides")
        return {}
    if not isinstance(parsed, dict):
        logger.warning("REVIEW_TIMEOUT_BY_TENANT_JSON must be a JSON object — ignoring")
        return {}
    out: dict[str, float] = {}
    for key, value in parsed.items():
        try:
            seconds = float(value)
        except (TypeError, ValueError):
            continue
        if seconds > 0:
            out[str(key)] = seconds
    return out
