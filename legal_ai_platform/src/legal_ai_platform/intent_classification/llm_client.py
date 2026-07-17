"""LLM client adapter for intent classification."""

from __future__ import annotations

import logging
import os
from typing import Protocol, runtime_checkable

logger = logging.getLogger(__name__)


@runtime_checkable
class LlmClient(Protocol):
    """Protocol for async LLM calls used by intent classification."""

    async def call(self, prompt: str, *, model: str = "summarizer") -> str:
        """Send a prompt and return the raw text response."""
        ...


class LangChainLlmClient:
    """Adapter wrapping LangChain chat models from research_agent.

    Supports an opt-in single-provider failover: the primary LLM_BASE_URL is
    often a single host (e.g. a Tailscale peer) with no DNS/load-balancer
    behind it. If LLM_BASE_URL_FALLBACK is set, a connection failure against
    the primary retries once against the fallback provider before raising.
    Unset (the default), behavior is unchanged.
    """

    _MODEL_ROLE_MAP = {
        "claude-haiku": "summarizer",
        "summarizer": "summarizer",
    }

    def __init__(self) -> None:
        # Cache model instances so get_chat_model() (which calls init_chat_model)
        # is not invoked on every single intent-classification or rewrite call.
        self._model_cache: dict = {}
        self._fallback_cache: dict = {}

    def _get_model(self, role: str):
        if role not in self._model_cache:
            from research_agent.model_config import get_chat_model
            self._model_cache[role] = get_chat_model(role)
        return self._model_cache[role]

    def _get_fallback_model(self, role: str):
        """Build (and cache) a fallback model from LLM_*_FALLBACK env vars.

        Returns None when LLM_BASE_URL_FALLBACK is not set — callers must
        treat that as "no fallback configured" and re-raise the original error.
        """
        fallback_base_url = os.environ.get("LLM_BASE_URL_FALLBACK")
        if not fallback_base_url:
            return None
        if role not in self._fallback_cache:
            from langchain.chat_models import init_chat_model

            model_name = os.environ.get("LLM_MODEL_FALLBACK") or os.environ.get("LLM_MODEL")
            if not model_name:
                logger.warning(
                    "LLM_BASE_URL_FALLBACK is set but no LLM_MODEL_FALLBACK/LLM_MODEL "
                    "configured — cannot build fallback model"
                )
                return None
            kwargs: dict = {"base_url": fallback_base_url, "model_provider": "openai"}
            api_key = os.environ.get("LLM_API_KEY_FALLBACK")
            if api_key:
                kwargs["api_key"] = api_key
            self._fallback_cache[role] = init_chat_model(model=model_name, **kwargs)
        return self._fallback_cache[role]

    async def call(self, prompt: str, *, model: str = "summarizer") -> str:
        from langchain_core.messages import HumanMessage

        role = self._MODEL_ROLE_MAP.get(model, model)
        chat_model = self._get_model(role)
        message = [HumanMessage(content=prompt)]
        try:
            resp = await chat_model.ainvoke(message)
        except Exception as exc:  # noqa: BLE001 - only recover when a fallback exists
            fallback = self._get_fallback_model(role)
            if fallback is None:
                raise
            logger.warning(
                "primary LLM call failed (%s) — retrying via LLM_BASE_URL_FALLBACK", exc
            )
            resp = await fallback.ainvoke(message)
        return str(getattr(resp, "content", "")).strip()
