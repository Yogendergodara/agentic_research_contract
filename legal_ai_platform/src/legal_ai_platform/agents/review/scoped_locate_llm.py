"""Locate LLM for Case 3 — find one contract clause for scoped check."""

from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass
from typing import Any, Protocol

import httpx

from legal_ai_platform.agents.review.scoped_prompts import (
    SCOPED_LOCATE_SYSTEM_PROMPT,
    build_scoped_locate_user_prompt,
)

logger = logging.getLogger(__name__)


@dataclass
class ScopedLocateResult:
    found: bool
    contract_quote: str
    section_id: str | None
    section_title: str | None
    confidence: float
    not_found_reason: str | None
    summary: str
    raw_ok: bool = True
    error_reason: str | None = None


class ScopedLocateLLM(Protocol):
    async def locate(
        self,
        *,
        query: str,
        contract_text: str,
        history_text: str = "",
    ) -> ScopedLocateResult: ...


@dataclass
class FixedScopedLocateLLM:
    result: ScopedLocateResult
    last_history_text: str | None = None
    last_contract_text: str | None = None

    async def locate(
        self,
        *,
        query: str,
        contract_text: str,
        history_text: str = "",
    ) -> ScopedLocateResult:
        self.last_history_text = history_text
        self.last_contract_text = contract_text
        return self.result


class HttpScopedLocateLLM:
    def __init__(
        self,
        *,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
        timeout_seconds: float = 30.0,
    ) -> None:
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
                os.getenv("SCOPED_CHECK_LLM_MODEL")
                or os.getenv("CONTRACT_QA_LLM_MODEL")
                or os.getenv("LLM_MODEL")
                or "gpt-4o-mini"
            )
        else:
            self.model = model
        self.timeout_seconds = timeout_seconds

    async def locate(
        self,
        *,
        query: str,
        contract_text: str,
        history_text: str = "",
    ) -> ScopedLocateResult:
        if not self.api_key:
            logger.warning("ScopedLocateLLM: missing API key")
            return _locate_error("missing_api_key")

        user_content = build_scoped_locate_user_prompt(
            query=query,
            contract_text=contract_text,
            history_text=history_text,
        )
        payload = {
            "model": self.model,
            "temperature": 0,
            "max_tokens": 600,
            "messages": [
                {"role": "system", "content": SCOPED_LOCATE_SYSTEM_PROMPT},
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
                response = await client.post(url, headers=headers, json=payload)
                response.raise_for_status()
                data = response.json()
            text = (
                data.get("choices", [{}])[0]
                .get("message", {})
                .get("content", "")
            )
            return parse_scoped_locate_json(text)
        except Exception as exc:
            logger.warning("ScopedLocateLLM failed: %s", exc)
            return _locate_error("llm_error")


def parse_scoped_locate_json(text: str) -> ScopedLocateResult:
    parsed = _extract_json_object(text)
    if not parsed:
        return _locate_error("unparseable_llm_json")

    found = bool(parsed.get("found", False))
    contract_quote = str(parsed.get("contract_quote") or "")
    section_id = parsed.get("section_id")
    section_title = parsed.get("section_title")
    if section_id is not None:
        section_id = str(section_id).strip() or None
    if section_title is not None:
        section_title = str(section_title).strip() or None
    try:
        confidence = float(parsed.get("confidence", 0.0))
    except (TypeError, ValueError):
        confidence = 0.0
    confidence = max(0.0, min(1.0, confidence))
    not_found_reason = parsed.get("not_found_reason")
    if not_found_reason is not None:
        not_found_reason = str(not_found_reason).strip() or None
    summary = str(parsed.get("summary") or "").strip()
    if found and not contract_quote.strip():
        return ScopedLocateResult(
            found=False,
            contract_quote="",
            section_id=None,
            section_title=None,
            confidence=0.0,
            not_found_reason="quote_missing",
            summary=summary or "Could not locate a verifiable clause.",
            raw_ok=True,
        )
    return ScopedLocateResult(
        found=found,
        contract_quote=contract_quote if found else "",
        section_id=section_id if found else None,
        section_title=section_title if found else None,
        confidence=confidence if found else 0.0,
        not_found_reason=None if found else (not_found_reason or "clause_not_found"),
        summary=summary or ("Located clause." if found else "Clause not found."),
        raw_ok=True,
    )


def _locate_error(reason: str) -> ScopedLocateResult:
    return ScopedLocateResult(
        found=False,
        contract_quote="",
        section_id=None,
        section_title=None,
        confidence=0.0,
        not_found_reason=reason,
        summary="I couldn’t locate a clause in the contract text right now.",
        raw_ok=False,
        error_reason=reason,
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
    match = re.search(r"\{.*\}", raw, flags=re.DOTALL)
    if not match:
        return None
    try:
        data = json.loads(match.group(0))
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None
