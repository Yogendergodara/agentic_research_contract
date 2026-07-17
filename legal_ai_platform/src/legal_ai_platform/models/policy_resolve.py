"""Shared pasted-policy resolution — one semantics for None vs []."""

from __future__ import annotations

from typing import Any

from legal_ai_platform.models.agent import AgentRequest, PolicyInput


def policies_is_provided(policies: Any) -> bool:
    """True when the client sent a non-empty policies list.

    ``None`` and ``[]`` both mean *not provided* (e.g. JSON default empty array).
    """
    return isinstance(policies, list) and len(policies) > 0


def coerce_policy_inputs(raw: Any) -> list[PolicyInput]:
    """Normalize dict / PolicyInput list to PolicyInput instances."""
    if not isinstance(raw, list):
        return []
    coerced: list[PolicyInput] = []
    for item in raw:
        if isinstance(item, PolicyInput):
            coerced.append(item)
        elif isinstance(item, dict):
            coerced.append(PolicyInput(**item))
    return coerced


def resolve_pasted_policies(request: AgentRequest, context: dict[str, Any]) -> list[PolicyInput]:
    """Resolve pasted policies: request → context → session.matter.

    Empty lists are skipped so matter fallback still works.
    """
    session_block = context.get("session") or {}
    matter = session_block.get("matter") or {}
    for source in (request.policies, context.get("policies"), matter.get("policies")):
        if not policies_is_provided(source):
            continue
        return coerce_policy_inputs(source)
    return []


def policies_from_request_layer(
    request: AgentRequest,
    context: dict[str, Any],
) -> list[PolicyInput] | None:
    """Policies supplied on this request only (not matter).

    Returns ``None`` when the client did not provide policies (including ``[]``).
    Returns a non-empty list when real policies were sent.
    """
    for source in (request.policies, context.get("policies")):
        if not policies_is_provided(source):
            continue
        return coerce_policy_inputs(source)
    return None


def has_pasted_policy_text(policies: Any) -> bool:
    """True if any policy item has non-empty pasted text."""
    if not policies_is_provided(policies):
        return False
    items = policies if isinstance(policies, list) else []
    for item in items:
        if isinstance(item, PolicyInput):
            if item.text and item.text.strip():
                return True
        elif isinstance(item, dict):
            text = item.get("text") or ""
            if str(text).strip():
                return True
        elif isinstance(item, str) and item.strip():
            return True
    return False
