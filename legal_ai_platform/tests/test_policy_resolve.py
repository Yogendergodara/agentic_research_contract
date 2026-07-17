"""Tests for pasted-policy resolution (None vs [] semantics)."""

from __future__ import annotations

from legal_ai_platform.models.agent import AgentRequest, PolicyInput
from legal_ai_platform.models.policy_resolve import (
    policies_from_request_layer,
    policies_is_provided,
    resolve_pasted_policies,
)
from legal_ai_platform.review_orch.router import _collect_signals


def test_policies_is_provided():
    assert policies_is_provided(None) is False
    assert policies_is_provided([]) is False
    assert policies_is_provided([PolicyInput(title="P", text="body")]) is True


def test_resolve_pasted_policies_empty_request_falls_back_to_matter():
    request = AgentRequest(
        query="review",
        policies=[],
        context={
            "session": {
                "matter": {"policies": [{"title": "Stored", "text": "Stored body"}]},
            }
        },
    )
    resolved = resolve_pasted_policies(request, request.effective_context())
    assert len(resolved) == 1
    assert resolved[0].text == "Stored body"


def test_policies_from_request_layer_empty_is_none():
    request = AgentRequest(query="x", policies=[])
    assert policies_from_request_layer(request, request.effective_context()) is None


def test_collect_signals_matter_policies_when_request_policies_empty():
    request = AgentRequest(
        query="try",
        contract_text="contract body",
        policies=[],
        context={
            "session": {
                "matter": {"policies": [{"title": "P", "text": "Policy body"}]},
            }
        },
    )
    signals = _collect_signals(request, request.effective_context())
    assert signals["has_pasted_policies"] is True
    assert signals["has_contract_text"] is True
