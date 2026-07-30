"""OpenAI-compatible vLLM client implementing BaseLLMClient."""

from __future__ import annotations

import asyncio
import logging
import os
import time
from typing import Any

import httpx

from legal_ai_reasoning import config
from legal_ai_reasoning.clients.base_llm_client import BaseLLMClient, LLMProviderError, LLMResponse
from legal_ai_reasoning.model_router import resolve_model_name

logger = logging.getLogger(__name__)

MAX_RETRIES = 2
BASE_RETRY_DELAY_MS = 500


def _thinking_disabled() -> bool:
    """Default OFF for Qwen/vLLM — thinking fills tokens and leaves content empty."""
    env = (os.getenv("LLM_ENABLE_THINKING") or "").strip().lower()
    if env:
        return env not in ("true", "1", "yes")
    return True


def _message_text(message: dict[str, Any]) -> str:
    """Prefer content; fall back to Qwen reasoning fields when content is null."""
    text = (message.get("content") or "").strip()
    if text:
        return text
    for key in ("reasoning_content", "reasoning"):
        alt = message.get(key)
        if isinstance(alt, str) and alt.strip():
            return alt.strip()
    return ""


class VLLMClient(BaseLLMClient):
    """
    Self-hosted vLLM provider using OpenAI-compatible /v1/chat/completions.

    Receives abstract model_tier and resolves the concrete model name
    via model_router.resolve_model_name(tier, "vllm_selfhosted").
    """

    def __init__(
        self,
        base_url: str | None = None,
        timeout_seconds: int | None = None,
        provider_name: str = "vllm_selfhosted",
    ) -> None:
        self.provider_name = provider_name
        raw_base = base_url or os.getenv("VLLM_BASE_URL", "http://localhost:8004/v1")
        self.base_url = raw_base.rstrip("/")
        self.timeout_seconds = timeout_seconds or config.DEFAULT_TIMEOUT_SECONDS
        self.api_key = (
            os.getenv("VLLM_API_KEY")
            or os.getenv("LLM_API_KEY")
            or os.getenv("MISTRAL_API_KEY")
            or ""
        )

    @property
    def chat_completions_url(self) -> str:
        return f"{self.base_url}/chat/completions"

    async def complete(
        self,
        prompt: str,
        model_tier: str,
        max_tokens: int = 1000,
        temperature: float = 0.3,
        json_mode: bool = False,
        request_id: str | None = None,
    ) -> LLMResponse:
        model_name = resolve_model_name(model_tier, self.provider_name)
        prompt_len = len(prompt)

        logger.info(
            "vllm_complete_start",
            extra={
                "request_id": request_id,
                "model_tier": model_tier,
                "model_name": model_name,
                "prompt_length_chars": prompt_len,
                "json_mode": json_mode,
            },
        )

        payload: dict[str, Any] = {
            "model": model_name,
            "messages": [{"role": "user", "content": prompt}],
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        # Qwen3: thinking ON often returns content=null and burns max_tokens.
        if _thinking_disabled():
            payload["chat_template_kwargs"] = {"enable_thinking": False}

        start = time.perf_counter()
        try:
            data = await self._post_with_retries(payload, request_id=request_id)
        except LLMProviderError:
            raise
        except Exception as exc:
            raise LLMProviderError(
                f"vLLM request failed: {exc}",
                provider=self.provider_name,
            ) from exc

        latency_ms = int((time.perf_counter() - start) * 1000)
        choice = (data.get("choices") or [{}])[0]
        message = choice.get("message") or {}
        text = _message_text(message)
        if not text:
            raise LLMProviderError(
                "vLLM returned empty completion",
                provider=self.provider_name,
            )

        usage = data.get("usage") or {}
        response = LLMResponse(
            text=text,
            tokens_prompt=int(usage.get("prompt_tokens") or 0),
            tokens_completion=int(usage.get("completion_tokens") or 0),
            latency_ms=latency_ms,
            model_used=str(data.get("model") or model_name),
            finish_reason=str(choice.get("finish_reason") or "stop"),
        )

        logger.info(
            "vllm_complete_end",
            extra={
                "request_id": request_id,
                "model_tier": model_tier,
                "model_name": response.model_used,
                "tokens_prompt": response.tokens_prompt,
                "tokens_completion": response.tokens_completion,
                "latency_ms": response.latency_ms,
                "finish_reason": response.finish_reason,
            },
        )
        return response

    async def health_check(self) -> bool:
        try:
            response = await self.complete(
                prompt="ping",
                model_tier="fast",
                max_tokens=1,
                temperature=0.0,
                request_id="health-check",
            )
            return bool(response.text)
        except Exception:
            logger.exception("vllm_health_check_failed")
            return False

    async def _post_with_retries(
        self,
        payload: dict[str, Any],
        request_id: str | None,
    ) -> dict[str, Any]:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        last_error: LLMProviderError | None = None

        for attempt in range(MAX_RETRIES + 1):
            try:
                async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                    response = await client.post(
                        self.chat_completions_url,
                        headers=headers,
                        json=payload,
                    )

                if response.status_code == 200:
                    return response.json()

                if response.status_code in (429, 503) and attempt < MAX_RETRIES:
                    delay = (BASE_RETRY_DELAY_MS / 1000) * (2**attempt)
                    logger.warning(
                        "vllm_transient_error_retry",
                        extra={
                            "request_id": request_id,
                            "status_code": response.status_code,
                            "attempt": attempt + 1,
                            "delay_seconds": delay,
                        },
                    )
                    await asyncio.sleep(delay)
                    continue

                raise LLMProviderError(
                    f"vLLM API error: HTTP {response.status_code} - {response.text[:300]}",
                    provider=self.provider_name,
                    status_code=response.status_code,
                )
            except httpx.TimeoutException as exc:
                last_error = LLMProviderError(
                    "vLLM request timed out",
                    provider=self.provider_name,
                )
                if attempt < MAX_RETRIES:
                    delay = (BASE_RETRY_DELAY_MS / 1000) * (2**attempt)
                    await asyncio.sleep(delay)
                    continue
                raise last_error from exc
            except httpx.HTTPError as exc:
                last_error = LLMProviderError(
                    f"vLLM HTTP error: {exc}",
                    provider=self.provider_name,
                )
                if attempt < MAX_RETRIES:
                    delay = (BASE_RETRY_DELAY_MS / 1000) * (2**attempt)
                    await asyncio.sleep(delay)
                    continue
                raise last_error from exc

        if last_error:
            raise last_error
        raise LLMProviderError("vLLM request failed", provider=self.provider_name)
