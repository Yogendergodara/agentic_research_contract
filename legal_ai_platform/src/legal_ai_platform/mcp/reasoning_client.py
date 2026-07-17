"""HTTP client for reasoning-mcp (centralized LLM tools)."""

from __future__ import annotations

from typing import Any, Literal

from legal_ai_platform.mcp.base_client import BaseMCPClient

SourceType = Literal["chat_history", "uploaded_document", "raw_text"]
SummaryLength = Literal["brief", "detailed"]


class ReasoningMCPClient(BaseMCPClient):
    """Typed client for reasoning-mcp /tools/* endpoints."""

    server_name = "reasoning-mcp"

    async def llm_call(
        self,
        prompt: str,
        *,
        model_tier: str = "medium",
        max_tokens: int = 1000,
        temperature: float = 0.3,
        json_mode: bool = False,
    ) -> dict[str, Any]:
        return await self._post(
            "/tools/llm_call",
            {
                "prompt": prompt,
                "model_tier": model_tier,
                "max_tokens": max_tokens,
                "temperature": temperature,
                "json_mode": json_mode,
            },
        )

    async def summarize(
        self,
        content: str,
        *,
        source_type: SourceType = "raw_text",
        length: SummaryLength = "brief",
        focus: str | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "source_type": source_type,
            "content": content,
            "length": length,
        }
        if focus:
            payload["focus"] = focus
        return await self._post("/tools/summarize", payload)

    async def structured_output(
        self,
        prompt: str,
        json_schema: dict[str, Any],
        *,
        model_tier: str = "medium",
    ) -> dict[str, Any]:
        return await self._post(
            "/tools/structured_output",
            {
                "prompt": prompt,
                "json_schema": json_schema,
                "model_tier": model_tier,
            },
        )

    async def verify_citation(
        self,
        source_text: str,
        citation_claim: str,
    ) -> dict[str, Any]:
        return await self._post(
            "/tools/verify_citation",
            {
                "source_text": source_text,
                "citation_claim": citation_claim,
            },
        )

    async def detect_hallucination(
        self,
        generated_text: str,
        source_context: str,
    ) -> dict[str, Any]:
        return await self._post(
            "/tools/detect_hallucination",
            {
                "generated_text": generated_text,
                "source_context": source_context,
            },
        )
