"""REVIEW_LLM_* overrides shared LLM_* for the compliance review model."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from review_agent.models import llm_gateway


def test_get_review_model_prefers_review_llm_env(monkeypatch):
    monkeypatch.setenv("REVIEW_LLM_MODEL", "nvidia/nemotron-3-nano")
    monkeypatch.setenv("REVIEW_LLM_BASE_URL", "http://100.71.181.78:8000/v1")
    monkeypatch.setenv("REVIEW_LLM_PROVIDER", "openai")
    monkeypatch.setenv("REVIEW_LLM_API_KEY", "not-needed")
    monkeypatch.setenv("LLM_MODEL", "llama-3.3-70b-versatile")
    monkeypatch.setenv("LLM_MODEL_REASONING", "openai/gpt-oss-120b")
    monkeypatch.setenv("LLM_BASE_URL", "https://api.groq.com/openai/v1")
    monkeypatch.setenv("LLM_PROVIDER", "openai")

    captured: dict = {}

    def _fake_init_chat_model(*, model, **kwargs):
        captured["model"] = model
        captured["kwargs"] = kwargs
        return MagicMock(name="chat-model")

    with (
        patch(
            "review_agent.models.llm_key_pool.pool_active",
            return_value=False,
        ),
        patch("langchain.chat_models.init_chat_model", side_effect=_fake_init_chat_model),
    ):
        model = llm_gateway.get_review_model(temperature=0.0)

    assert model is not None
    assert captured["model"] == "nvidia/nemotron-3-nano"
    assert captured["kwargs"]["base_url"] == "http://100.71.181.78:8000/v1"
    assert captured["kwargs"]["api_key"] == "not-needed"
    assert captured["kwargs"]["model_provider"] == "openai"
