"""Shared pytest fixtures for Reasoning MCP tests."""

from __future__ import annotations

import json
from collections import defaultdict
from typing import Any

import pytest
from fastapi.testclient import TestClient

from legal_ai_reasoning import config
from legal_ai_reasoning.clients.base_llm_client import BaseLLMClient, LLMProviderError, LLMResponse
from legal_ai_reasoning.main import app


class MockLLMClient(BaseLLMClient):
    """Deterministic mock client for tests — no network calls."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.responses: dict[str, list[str]] = defaultdict(list)
        self.health_ok = True
        self.fail_with: LLMProviderError | None = None

    def queue_response(self, key: str, text: str) -> None:
        self.responses[key].append(text)

    def queue_default(self, text: str) -> None:
        self.queue_response("default", text)

    async def complete(
        self,
        prompt: str,
        model_tier: str,
        max_tokens: int = 1000,
        temperature: float = 0.3,
        json_mode: bool = False,
        request_id: str | None = None,
    ) -> LLMResponse:
        self.calls.append(
            {
                "prompt": prompt,
                "model_tier": model_tier,
                "max_tokens": max_tokens,
                "temperature": temperature,
                "json_mode": json_mode,
                "request_id": request_id,
            }
        )

        if self.fail_with is not None:
            raise self.fail_with

        key = "default"
        if "verify_citation" in prompt.lower() or "citation verifier" in prompt.lower():
            key = "verify_citation"
        elif "hallucination detector" in prompt.lower():
            key = "detect_hallucination"
        elif "chunk summaries" in prompt.lower():
            key = "summarize_reduce"
        elif "summarize" in prompt.lower() or "summarization assistant" in prompt.lower():
            key = "summarize"
        elif "validation errors" in prompt.lower():
            key = "structured_output_retry"
        elif "matching this schema" in prompt.lower():
            key = "structured_output"

        queued = self.responses.get(key) or self.responses.get("default")
        if not queued:
            text = json.dumps({"summary": "mock", "key_points": ["mock point"]})
        else:
            text = queued.pop(0)

        return LLMResponse(
            text=text,
            tokens_prompt=10,
            tokens_completion=20,
            latency_ms=5,
            model_used=f"mock-{model_tier}",
            finish_reason="stop",
        )

    async def health_check(self) -> bool:
        return self.health_ok


@pytest.fixture
def mock_client() -> MockLLMClient:
    client = MockLLMClient()
    config.reset_llm_client()
    config.set_llm_client(client)
    yield client
    config.reset_llm_client()


@pytest.fixture
def client(mock_client: MockLLMClient) -> TestClient:
    del mock_client  # injected for side effect
    return TestClient(app)
