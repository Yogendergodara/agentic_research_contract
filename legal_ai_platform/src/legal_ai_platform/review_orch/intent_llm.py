"""Small LLM client that picks a review mode from the user query."""

from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass
from typing import Any, Protocol

import httpx

from legal_ai_platform.review_orch.llm_http_retry import (
    LlmHttpRetryError,
    post_chat_completions_with_retry,
)
from legal_ai_platform.review_orch.modes import (
    ReviewMode,
    ReviewModeDecision,
    normalize_review_mode,
)
from legal_ai_platform.review_orch.prompts import (
    INTENT_SYSTEM_PROMPT,
    build_intent_user_prompt,
)

logger = logging.getLogger(__name__)


class IntentLLM(Protocol):
    """Picks a review mode for a query."""

    async def classify(
        self,
        query: str,
        *,
        signals: dict[str, Any] | None = None,
    ) -> ReviewModeDecision:
        """Return a mode decision for the review lane."""
        ...


@dataclass
class FixedIntentLLM:
    """Deterministic intent (tests / offline)."""

    mode: ReviewMode = "policy_compare"
    confidence: float = 1.0
    reason: str = "fixed_intent"

    async def classify(
        self,
        query: str,
        *,
        signals: dict[str, Any] | None = None,
    ) -> ReviewModeDecision:
        return ReviewModeDecision(
            mode=self.mode,
            confidence=self.confidence,
            reason=self.reason,
            intent_source="llm",
            rationale="fixed",
            signals=dict(signals or {}),
        )


class HttpIntentLLM:
    """OpenAI-compatible chat completions call for intent routing."""

    def __init__(
        self,
        *,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
        timeout_seconds: float = 5.0,
        fallback_mode: ReviewMode = "policy_compare",
        fail_closed: bool = True,
        max_retries: int = 2,
        backoff_base_seconds: float = 2.0,
        backoff_max_seconds: float = 8.0,
    ) -> None:
        # Explicit api_key="" means offline/fallback (do not read .env).
        if api_key is None:
            self.api_key = (
                os.getenv("LLM_API_KEY")
                or os.getenv("OPENAI_API_KEY")
                or os.getenv("MISTRAL_API_KEY")
                or ""
            )
        else:
            self.api_key = api_key
        if base_url is None:
            self.base_url = (os.getenv("LLM_BASE_URL") or "https://api.openai.com/v1").rstrip("/")
        else:
            self.base_url = base_url.rstrip("/")
        if model is None:
            self.model = (
                os.getenv("REVIEW_INTENT_LLM_MODEL")
                or os.getenv("LLM_MODEL")
                or "gpt-4o-mini"
            )
        else:
            self.model = model
        self.timeout_seconds = timeout_seconds
        self.fallback_mode = fallback_mode
        self.fail_closed = fail_closed
        self.max_retries = max_retries
        self.backoff_base_seconds = backoff_base_seconds
        self.backoff_max_seconds = backoff_max_seconds

    async def classify(
        self,
        query: str,
        *,
        signals: dict[str, Any] | None = None,
    ) -> ReviewModeDecision:
        signals = dict(signals or {})
        if not self.api_key:
            logger.warning("IntentLLM: no API key; fail_closed=%s", self.fail_closed)
            return self._handle_failure(
                signals,
                reason="missing_api_key",
                intent_fail_reason="missing_api_key",
            )

        user_content = build_intent_user_prompt(query, signals)
        payload = {
            "model": self.model,
            "temperature": 0,
            "max_tokens": 120,
            "messages": [
                {"role": "system", "content": INTENT_SYSTEM_PROMPT},
                {"role": "user", "content": user_content},
            ],
        }
        url = f"{self.base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(self.timeout_seconds)) as client:
                data, retry_count = await post_chat_completions_with_retry(
                    client=client,
                    url=url,
                    headers=headers,
                    payload=payload,
                    max_retries=self.max_retries,
                    backoff_base_seconds=self.backoff_base_seconds,
                    backoff_max_seconds=self.backoff_max_seconds,
                )
            text = (
                data.get("choices", [{}])[0]
                .get("message", {})
                .get("content", "")
            )
            return self._parse_decision(text, signals, llm_retry_count=retry_count)
        except LlmHttpRetryError as exc:
            logger.warning(
                "IntentLLM failed (%s); fail_closed=%s retries=%s",
                exc,
                self.fail_closed,
                exc.retry_count,
            )
            return self._handle_failure(
                signals,
                reason="llm_error",
                intent_fail_reason=exc.fail_reason,
                llm_retry_count=exc.retry_count,
            )
        except Exception as exc:
            logger.warning(
                "IntentLLM failed (%s); fail_closed=%s",
                exc,
                self.fail_closed,
            )
            return self._handle_failure(
                signals,
                reason="llm_error",
                intent_fail_reason="llm_error",
            )

    def _handle_failure(
        self,
        signals: dict[str, Any],
        *,
        reason: str,
        intent_fail_reason: str,
        llm_retry_count: int = 0,
    ) -> ReviewModeDecision:
        if self.fail_closed:
            return ReviewModeDecision(
                mode=self.fallback_mode,
                confidence=0.0,
                reason="intent_unavailable",
                intent_source="unavailable",
                rationale="intent llm unavailable",
                signals=signals,
                routing_unavailable=True,
                intent_fail_reason=intent_fail_reason,
                llm_retry_count=llm_retry_count,
            )
        return ReviewModeDecision(
            mode=self.fallback_mode,
            confidence=0.0,
            reason=reason,
            intent_source="fallback",
            rationale="intent llm unavailable",
            signals=signals,
            intent_fail_reason=intent_fail_reason,
            llm_retry_count=llm_retry_count,
        )

    def _parse_decision(
        self,
        text: str,
        signals: dict[str, Any],
        *,
        llm_retry_count: int = 0,
    ) -> ReviewModeDecision:
        parsed = _extract_json_object(text)
        if not parsed:
            return self._handle_failure(
                signals,
                reason="unparseable_llm_json",
                intent_fail_reason="unparseable_llm_json",
                llm_retry_count=llm_retry_count,
            )

        mode = normalize_review_mode(str(parsed.get("mode", "")))
        if mode is None:
            return self._handle_failure(
                signals,
                reason="invalid_llm_mode",
                intent_fail_reason="invalid_mode",
                llm_retry_count=llm_retry_count,
            )

        try:
            confidence = float(parsed.get("confidence", 0.5))
        except (TypeError, ValueError):
            confidence = 0.5
        confidence = max(0.0, min(1.0, confidence))
        rationale = str(parsed.get("rationale") or "")[:200]

        return ReviewModeDecision(
            mode=mode,
            confidence=confidence,
            reason="llm_intent",
            intent_source="llm",
            rationale=rationale,
            signals=signals,
            llm_retry_count=llm_retry_count,
        )


def _extract_json_object(text: str) -> dict[str, Any] | None:
    raw = (text or "").strip()
    if not raw:
        return None
    try:
        data = json.loads(raw)
        if isinstance(data, dict):
            return data
    except json.JSONDecodeError:
        pass
    match = re.search(r"\{[^{}]*\}", raw, flags=re.DOTALL)
    if not match:
        return None
    try:
        data = json.loads(match.group(0))
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None
