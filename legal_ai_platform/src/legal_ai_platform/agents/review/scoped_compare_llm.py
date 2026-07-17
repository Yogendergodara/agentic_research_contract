"""Compare LLM for Case 3 — one clause vs policy hits."""

from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx

from legal_ai_platform.agents.review.scoped_prompts import (
    SCOPED_COMPARE_SYSTEM_PROMPT,
    build_scoped_compare_user_prompt,
)

logger = logging.getLogger(__name__)

VERDICTS = frozenset(
    {"gap", "conflict", "compliant", "insufficient_policy_evidence", "clause_not_found"}
)
COMPARE_VERDICTS = frozenset(
    {"gap", "conflict", "compliant", "insufficient_policy_evidence"}
)


@dataclass
class ScopedCompareResult:
    verdict: str
    compliant: bool
    summary: str
    policy_quotes: list[str] = field(default_factory=list)
    supporting_hit_indices: list[int] = field(default_factory=list)
    confidence: float = 0.0
    raw_ok: bool = True
    error_reason: str | None = None


class ScopedCompareLLM(Protocol):
    async def compare(
        self,
        *,
        query: str,
        contract_quote: str,
        policy_hits_text: str,
    ) -> ScopedCompareResult: ...


@dataclass
class FixedScopedCompareLLM:
    result: ScopedCompareResult

    async def compare(
        self,
        *,
        query: str,
        contract_quote: str,
        policy_hits_text: str,
    ) -> ScopedCompareResult:
        return self.result


class HttpScopedCompareLLM:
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

    async def compare(
        self,
        *,
        query: str,
        contract_quote: str,
        policy_hits_text: str,
    ) -> ScopedCompareResult:
        if not self.api_key:
            logger.warning("ScopedCompareLLM: missing API key")
            return _compare_error("missing_api_key")

        user_content = build_scoped_compare_user_prompt(
            query=query,
            contract_quote=contract_quote,
            policy_hits_text=policy_hits_text,
        )
        payload = {
            "model": self.model,
            "temperature": 0,
            "max_tokens": 700,
            "messages": [
                {"role": "system", "content": SCOPED_COMPARE_SYSTEM_PROMPT},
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
            return parse_scoped_compare_json(text)
        except Exception as exc:
            logger.warning("ScopedCompareLLM failed: %s", exc)
            return _compare_error("llm_error")


def parse_scoped_compare_json(text: str) -> ScopedCompareResult:
    parsed = _extract_json_object(text)
    if not parsed:
        return _compare_error("unparseable_llm_json")

    verdict = str(parsed.get("verdict") or "").strip().lower()
    if verdict not in COMPARE_VERDICTS:
        verdict = "insufficient_policy_evidence"
    compliant = bool(parsed.get("compliant", False)) and verdict == "compliant"
    summary = str(parsed.get("summary") or "").strip()
    if not summary:
        return _compare_error("empty_summary")
    quotes_raw = parsed.get("policy_quotes") or []
    policy_quotes: list[str] = []
    if isinstance(quotes_raw, list):
        for item in quotes_raw[:5]:
            s = str(item).strip()
            if s:
                policy_quotes.append(s)
    try:
        confidence = float(parsed.get("confidence", 0.0))
    except (TypeError, ValueError):
        confidence = 0.0
    confidence = max(0.0, min(1.0, confidence))
    supporting_hit_indices = normalize_supporting_hit_indices(
        parsed.get("supporting_hit_indices")
    )
    if compliant and not policy_quotes:
        return ScopedCompareResult(
            verdict="insufficient_policy_evidence",
            compliant=False,
            summary=summary,
            policy_quotes=[],
            supporting_hit_indices=[],
            confidence=0.0,
            raw_ok=True,
        )
    return ScopedCompareResult(
        verdict=verdict,
        compliant=compliant,
        summary=summary,
        policy_quotes=policy_quotes,
        supporting_hit_indices=supporting_hit_indices,
        confidence=confidence,
        raw_ok=True,
    )


def normalize_supporting_hit_indices(
    raw: Any,
    *,
    hit_count: int | None = None,
) -> list[int]:
    """Parse optional 1-based hit indices; drop invalid / out-of-range; dedupe order-preserving."""
    if not isinstance(raw, list):
        return []
    out: list[int] = []
    seen: set[int] = set()
    for item in raw:
        try:
            idx = int(item)
        except (TypeError, ValueError):
            continue
        if idx < 1:
            continue
        if hit_count is not None and idx > hit_count:
            continue
        if idx in seen:
            continue
        seen.add(idx)
        out.append(idx)
    return out


def _compare_error(reason: str) -> ScopedCompareResult:
    return ScopedCompareResult(
        verdict="insufficient_policy_evidence",
        compliant=False,
        summary="I couldn’t complete the scoped policy comparison right now.",
        policy_quotes=[],
        supporting_hit_indices=[],
        confidence=0.0,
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
