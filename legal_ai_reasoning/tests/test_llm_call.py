import json

import pytest

from legal_ai_reasoning.clients.base_llm_client import LLMProviderError
from legal_ai_reasoning.model_router import resolve_model_name


def test_resolve_model_name_mistral_fast():
    assert resolve_model_name("fast", "mistral") == "mistral-small-latest"


def test_resolve_model_name_vllm_complex():
    assert resolve_model_name("complex", "vllm_selfhosted") == "nvidia/nemotron-3-nano"


def test_unknown_tier_raises():
    with pytest.raises(ValueError, match="Unknown model tier"):
        resolve_model_name("ultra", "mistral")


def test_unknown_provider_raises():
    with pytest.raises(ValueError, match="Unknown LLM provider"):
        resolve_model_name("fast", "unknown_provider")


def test_llm_call_success(client, mock_client):
    mock_client.queue_default("Hello from mock")
    response = client.post(
        "/tools/llm_call",
        json={"prompt": "Say hello", "model_tier": "fast"},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["text"] == "Hello from mock"
    assert data["model_used"] == "mock-fast"
    assert "request_id" in data


def test_llm_call_provider_error_returns_502(client, mock_client):
    mock_client.fail_with = LLMProviderError("rate limited", provider="mistral", status_code=429)
    response = client.post(
        "/tools/llm_call",
        json={"prompt": "Say hello", "model_tier": "fast"},
    )
    assert response.status_code == 502
    assert response.json()["detail"]["error"] == "llm_provider_error"


def test_llm_call_missing_field_returns_422(client):
    response = client.post("/tools/llm_call", json={"model_tier": "fast"})
    assert response.status_code == 422
