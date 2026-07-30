"""Separate LLM client for ContractAgent (Case 1)."""

from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx

from legal_ai_platform.llm_env import resolve_llm_api_key
from legal_ai_platform.review_orch.llm_http_retry import (
    LlmHttpRetryError,
    post_chat_completions_with_retry,
)
from legal_ai_platform.agents.contracts.prompts import (
    CONTRACT_QA_SYSTEM_PROMPT,
    build_contract_qa_user_prompt,
)
from legal_ai_platform.agents.contracts.quote_check import coerce_question_type

logger = logging.getLogger(__name__)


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


@dataclass
class ContractQaResult:
    """Parsed QA model output before grounding post-checks."""

    question_type: str
    found: bool
    summary: str
    section_id: str | None
    section_title: str | None
    contract_quote: str
    confidence: float
    not_found_reason: str | None
    suggestions: list[str] = field(default_factory=list)
    raw_ok: bool = True
    error_reason: str | None = None


class ContractQaLLM(Protocol):
    async def answer(
        self,
        *,
        query: str,
        contract_text: str,
        history_text: str,
        memory_text: str,
    ) -> ContractQaResult: ...


@dataclass
class FixedContractQaLLM:
    """Deterministic QA for tests."""

    result: ContractQaResult

    async def answer(
        self,
        *,
        query: str,
        contract_text: str,
        history_text: str,
        memory_text: str,
    ) -> ContractQaResult:
        return self.result


class HttpContractQaLLM:
    """OpenAI-compatible chat completions for contract Q&A."""

    def __init__(
        self,
        *,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
        timeout_seconds: float = 30.0,
        max_retries: int = 2,
        backoff_base_seconds: float = 2.0,
        backoff_max_seconds: float = 8.0,
    ) -> None:
        self.api_key = resolve_llm_api_key(api_key)
        if base_url is None:
            self.base_url = (os.getenv("LLM_BASE_URL") or "https://api.openai.com/v1").rstrip("/")
        else:
            self.base_url = base_url.rstrip("/")
        if model is None:
            self.model = (
                os.getenv("CONTRACT_QA_LLM_MODEL")
                or os.getenv("LLM_MODEL")
                or "gpt-4o-mini"
            )
        else:
            self.model = model
        self.timeout_seconds = timeout_seconds
        self.max_retries = max_retries
        self.backoff_base_seconds = backoff_base_seconds
        self.backoff_max_seconds = backoff_max_seconds

    async def answer(
        self,
        *,
        query: str,
        contract_text: str,
        history_text: str,
        memory_text: str,
    ) -> ContractQaResult:
        if not self.api_key:
            logger.warning("ContractQaLLM: missing API key")
            return _error_result("missing_api_key")

        user_content = build_contract_qa_user_prompt(
            query=query,
            contract_text=contract_text,
            history_text=history_text,
            memory_text=memory_text,
        )
        payload: dict[str, Any] = {
            "model": self.model,
            "temperature": 0,
            "max_tokens": 1600,
            "messages": [
                {"role": "system", "content": CONTRACT_QA_SYSTEM_PROMPT},
                {"role": "user", "content": user_content},
            ],
        }
        # Qwen3: thinking ON often returns content=null and burns max_tokens.
        if _thinking_disabled():
            payload["chat_template_kwargs"] = {"enable_thinking": False}
        url = f"{self.base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(self.timeout_seconds)) as client:
                data, _retry_count = await post_chat_completions_with_retry(
                    client=client,
                    url=url,
                    headers=headers,
                    payload=payload,
                    max_retries=self.max_retries,
                    backoff_base_seconds=self.backoff_base_seconds,
                    backoff_max_seconds=self.backoff_max_seconds,
                )
            message = (data.get("choices") or [{}])[0].get("message") or {}
            text = _message_text(message)
            return parse_contract_qa_json(text)
        except LlmHttpRetryError as exc:
            logger.warning("ContractQaLLM failed (%s)", exc)
            return _error_result(exc.fail_reason if exc.fail_reason != "llm_error" else "llm_error")
        except Exception as exc:
            logger.warning("ContractQaLLM failed: %s", exc)
            return _error_result("llm_error")


def parse_contract_qa_json(text: str) -> ContractQaResult:
    parsed = _extract_json_object(text)
    if not parsed:
        return _error_result("unparseable_llm_json")

    question_type = coerce_question_type(parsed.get("question_type"))
    found = bool(parsed.get("found", False))
    summary = str(parsed.get("summary") or "").strip()
    section_id = parsed.get("section_id")
    section_title = parsed.get("section_title")
    if section_id is not None:
        section_id = str(section_id).strip() or None
    if section_title is not None:
        section_title = str(section_title).strip() or None
    contract_quote = str(parsed.get("contract_quote") or "")
    try:
        confidence = float(parsed.get("confidence", 0.0))
    except (TypeError, ValueError):
        confidence = 0.0
    confidence = max(0.0, min(1.0, confidence))
    not_found_reason = parsed.get("not_found_reason")
    if not_found_reason is not None:
        not_found_reason = str(not_found_reason).strip() or None
    suggestions_raw = parsed.get("suggestions") or []
    suggestions: list[str] = []
    if isinstance(suggestions_raw, list):
        for item in suggestions_raw[:3]:
            s = str(item).strip()
            if s:
                suggestions.append(s)

    if not summary:
        return _error_result("empty_summary")

    return ContractQaResult(
        question_type=question_type,
        found=found,
        summary=summary,
        section_id=section_id,
        section_title=section_title,
        contract_quote=contract_quote,
        confidence=confidence,
        not_found_reason=not_found_reason,
        suggestions=suggestions,
        raw_ok=True,
    )


def _error_result(reason: str) -> ContractQaResult:
    return ContractQaResult(
        question_type="explain",
        found=False,
        summary=(
            "I couldn’t complete contract Q&A right now (model/service error). Please retry."
        ),
        section_id=None,
        section_title=None,
        contract_quote="",
        confidence=0.0,
        not_found_reason=reason,
        suggestions=[],
        raw_ok=False,
        error_reason=reason,
    )


def _extract_json_object(text: str) -> dict[str, Any] | None:
    raw = (text or "").strip()
    if not raw:
        return None
    # Strip markdown fences Qwen often wraps around JSON.
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", raw, flags=re.IGNORECASE)
    if fence:
        raw = fence.group(1).strip()
    try:
        data = json.loads(raw)
        if isinstance(data, dict):
            return data
    except json.JSONDecodeError:
        pass
    # Prefer outermost object for nested JSON
    match = re.search(r"\{.*\}", raw, flags=re.DOTALL)
    if not match:
        return None
    try:
        data = json.loads(match.group(0))
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None
