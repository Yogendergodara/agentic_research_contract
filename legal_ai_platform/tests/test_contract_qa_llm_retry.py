"""Case 1 QA LLM 429 retry (Phase 1 P0-R)."""

from __future__ import annotations

import pytest

from legal_ai_platform.agents.contracts.qa_llm import HttpContractQaLLM


def test_contract_qa_llm_resolves_groq_api_key_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Regression: LLM_API_KEY="" (the compose default) must fall through to
    GROQ_API_KEY rather than leaving the client permanently unauthenticated."""
    for var in ("LLM_API_KEY", "GROQ_API_KEY", "OPENAI_API_KEY", "NVIDIA_API_KEY", "MISTRAL_API_KEY"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("LLM_API_KEY", "")
    monkeypatch.setenv("GROQ_API_KEY", "groq-test-key")

    llm = HttpContractQaLLM(api_key=None, base_url="https://example.test/v1")
    assert llm.api_key == "groq-test-key"


@pytest.mark.asyncio
async def test_contract_qa_llm_succeeds_after_internal_retry(monkeypatch: pytest.MonkeyPatch):
    """Helper may retry internally; QA path still parses a successful body."""
    llm = HttpContractQaLLM(
        api_key="test-key",
        base_url="https://example.test/v1",
        max_retries=2,
    )

    async def _fake_retry(**_kwargs):
        return {
            "choices": [
                {
                    "message": {
                        "content": (
                            '{"question_type":"explain","found":true,'
                            '"summary":"Payment is due in 30 days.",'
                            '"contract_quote":"payment is due in 30 days",'
                            '"confidence":0.9}'
                        )
                    }
                }
            ]
        }, 1

    monkeypatch.setattr(
        "legal_ai_platform.agents.contracts.qa_llm.post_chat_completions_with_retry",
        _fake_retry,
    )

    result = await llm.answer(
        query="What about payment?",
        contract_text="Payment is due in 30 days.",
        history_text="",
        memory_text="",
    )
    assert result.raw_ok is True


@pytest.mark.asyncio
async def test_contract_qa_llm_exhausted_429_returns_error(monkeypatch: pytest.MonkeyPatch):
    llm = HttpContractQaLLM(api_key="test-key", base_url="https://example.test/v1")

    async def _fake_retry(**_kwargs):
        from legal_ai_platform.review_orch.llm_http_retry import LlmHttpRetryError

        raise LlmHttpRetryError("rate limited", fail_reason="rate_limit", retry_count=2)

    monkeypatch.setattr(
        "legal_ai_platform.agents.contracts.qa_llm.post_chat_completions_with_retry",
        _fake_retry,
    )

    result = await llm.answer(
        query="What about payment?",
        contract_text="Payment is due in 30 days.",
        history_text="",
        memory_text="",
    )
    assert result.raw_ok is False
    assert result.error_reason == "rate_limit"
