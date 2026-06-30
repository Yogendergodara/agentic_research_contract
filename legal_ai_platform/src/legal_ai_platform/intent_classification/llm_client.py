"""LLM client adapter for intent classification."""

from __future__ import annotations

from typing import Protocol, runtime_checkable


@runtime_checkable
class LlmClient(Protocol):
    """Protocol for async LLM calls used by intent classification."""

    async def call(self, prompt: str, *, model: str = "summarizer") -> str:
        """Send a prompt and return the raw text response."""
        ...


class LangChainLlmClient:
    """Adapter wrapping LangChain chat models from deep_research_from_scratch."""

    _MODEL_ROLE_MAP = {
        "claude-haiku": "summarizer",
        "summarizer": "summarizer",
    }

    def __init__(self) -> None:
        # Cache model instances so get_chat_model() (which calls init_chat_model)
        # is not invoked on every single intent-classification or rewrite call.
        self._model_cache: dict = {}

    def _get_model(self, role: str):
        if role not in self._model_cache:
            from deep_research_from_scratch.model_config import get_chat_model
            self._model_cache[role] = get_chat_model(role)
        return self._model_cache[role]

    async def call(self, prompt: str, *, model: str = "summarizer") -> str:
        from langchain_core.messages import HumanMessage

        role = self._MODEL_ROLE_MAP.get(model, model)
        chat_model = self._get_model(role)
        resp = await chat_model.ainvoke([HumanMessage(content=prompt)])
        return str(getattr(resp, "content", "")).strip()
