"""Tests for review-lane IntentLLM parsing and fallback."""

from __future__ import annotations

import pytest

from legal_ai_platform.review_orch.intent_llm import FixedIntentLLM, HttpIntentLLM
from legal_ai_platform.review_orch.llm_http_retry import LlmHttpRetryError
from legal_ai_platform.review_orch.prompts import INTENT_SYSTEM_PROMPT


def test_intent_prompt_is_in_review_orch_prompts():
    assert "contract_qa" in INTENT_SYSTEM_PROMPT
    assert "policy_compare" in INTENT_SYSTEM_PROMPT
    assert "scoped_check" in INTENT_SYSTEM_PROMPT
    assert "adhoc_test" in INTENT_SYSTEM_PROMPT
    assert "has_request_quote" in INTENT_SYSTEM_PROMPT
    assert "has_session_quote" in INTENT_SYSTEM_PROMPT
    assert "Be dynamic" in INTENT_SYSTEM_PROMPT
    assert "has_policy_ids" in INTENT_SYSTEM_PROMPT
    assert "company standard" in INTENT_SYSTEM_PROMPT.lower()
    assert "Anti-patterns" in INTENT_SYSTEM_PROMPT


def test_intent_user_prompt_includes_request_vs_session_signals():
    from legal_ai_platform.review_orch.prompts import build_intent_user_prompt

    text = build_intent_user_prompt(
        "Does payment match policy?",
        signals={
            "has_request_quote": True,
            "has_session_quote": False,
            "has_pasted_policies": True,
        },
    )
    assert "has_request_quote: True" in text
    assert "has_session_quote: False" in text
    assert "hard-routes only when pasted policies" in text
    assert "has_policy_ids alone does NOT mean policy_compare" in text
    assert "Named topic vs policy" in text


@pytest.mark.asyncio
async def test_fixed_intent_llm_returns_configured_mode():
    llm = FixedIntentLLM(mode="contract_qa", confidence=0.8)
    decision = await llm.classify("What does indemnity say?")
    assert decision.mode == "contract_qa"
    assert decision.intent_source == "llm"
    assert decision.confidence == 0.8


def _mock_retry_success(content: str):
    async def _fake(**_kwargs):
        return {"choices": [{"message": {"content": content}}]}, 0

    return _fake


@pytest.mark.asyncio
async def test_http_intent_llm_parses_json_content(monkeypatch: pytest.MonkeyPatch):
    llm = HttpIntentLLM(api_key="test-key", base_url="https://example.test/v1", timeout_seconds=2)
    monkeypatch.setattr(
        "legal_ai_platform.review_orch.intent_llm.post_chat_completions_with_retry",
        _mock_retry_success(
            '{"mode":"scoped_check","confidence":0.91,"rationale":"one clause check"}'
        ),
    )

    decision = await llm.classify(
        "Does this payment line match policy?",
        signals={"has_contract": True, "has_quote_or_section": True},
    )
    assert decision.mode == "scoped_check"
    assert decision.intent_source == "llm"
    assert decision.confidence == 0.91
    assert decision.reason == "llm_intent"


@pytest.mark.asyncio
async def test_http_intent_llm_invalid_mode_fail_closed_unavailable(monkeypatch: pytest.MonkeyPatch):
    llm = HttpIntentLLM(
        api_key="test-key",
        base_url="https://example.test/v1",
        fallback_mode="policy_compare",
        fail_closed=True,
    )
    monkeypatch.setattr(
        "legal_ai_platform.review_orch.intent_llm.post_chat_completions_with_retry",
        _mock_retry_success('{"mode":"research","confidence":1}'),
    )

    decision = await llm.classify("hello")
    assert decision.routing_unavailable is True
    assert decision.intent_source == "unavailable"
    assert decision.intent_fail_reason == "invalid_mode"
    assert decision.reason == "intent_unavailable"


@pytest.mark.asyncio
async def test_http_intent_llm_invalid_mode_legacy_fallback(monkeypatch: pytest.MonkeyPatch):
    llm = HttpIntentLLM(
        api_key="test-key",
        base_url="https://example.test/v1",
        fallback_mode="policy_compare",
        fail_closed=False,
    )
    monkeypatch.setattr(
        "legal_ai_platform.review_orch.intent_llm.post_chat_completions_with_retry",
        _mock_retry_success('{"mode":"research","confidence":1}'),
    )

    decision = await llm.classify("hello")
    assert decision.mode == "policy_compare"
    assert decision.intent_source == "fallback"
    assert decision.reason == "invalid_llm_mode"
    assert decision.routing_unavailable is False


@pytest.mark.asyncio
async def test_http_intent_llm_missing_key_fail_closed():
    llm = HttpIntentLLM(api_key="", fallback_mode="policy_compare", fail_closed=True)
    decision = await llm.classify("review this")
    assert decision.routing_unavailable is True
    assert decision.intent_source == "unavailable"
    assert decision.intent_fail_reason == "missing_api_key"


def test_http_intent_llm_resolves_groq_api_key_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Regression: LLM_API_KEY="" (the compose default) must fall through to
    GROQ_API_KEY rather than leaving the client permanently fail-closed."""
    for var in ("LLM_API_KEY", "GROQ_API_KEY", "OPENAI_API_KEY", "NVIDIA_API_KEY", "MISTRAL_API_KEY"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("LLM_API_KEY", "")
    monkeypatch.setenv("GROQ_API_KEY", "groq-test-key")

    llm = HttpIntentLLM(api_key=None, base_url="https://example.test/v1")
    assert llm.api_key == "groq-test-key"


@pytest.mark.asyncio
async def test_http_intent_llm_missing_key_legacy_fallback():
    llm = HttpIntentLLM(api_key="", fallback_mode="policy_compare", fail_closed=False)
    decision = await llm.classify("review this")
    assert decision.mode == "policy_compare"
    assert decision.intent_source == "fallback"
    assert decision.reason == "missing_api_key"


@pytest.mark.asyncio
async def test_http_intent_llm_http_error_fail_closed(monkeypatch: pytest.MonkeyPatch):
    llm = HttpIntentLLM(api_key="test-key", base_url="https://example.test/v1", fail_closed=True)

    async def _raise_rate_limit(**_kwargs):
        raise LlmHttpRetryError("rate limited", fail_reason="rate_limit", retry_count=2)

    monkeypatch.setattr(
        "legal_ai_platform.review_orch.intent_llm.post_chat_completions_with_retry",
        _raise_rate_limit,
    )

    decision = await llm.classify("review this")
    assert decision.routing_unavailable is True
    assert decision.intent_fail_reason == "rate_limit"
    assert decision.llm_retry_count == 2


@pytest.mark.asyncio
async def test_http_intent_llm_parses_fenced_json(monkeypatch: pytest.MonkeyPatch):
    llm = HttpIntentLLM(api_key="k", base_url="https://example.test/v1")
    monkeypatch.setattr(
        "legal_ai_platform.review_orch.intent_llm.post_chat_completions_with_retry",
        _mock_retry_success(
            'Here:\n{"mode":"contract_qa","confidence":0.7,"rationale":"ask"}\n'
        ),
    )
    decision = await llm.classify("what does section 8 say?")
    assert decision.mode == "contract_qa"
    assert decision.intent_source == "llm"
