"""POST /tools/summarize"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any

from fastapi import APIRouter, Header, HTTPException

from legal_ai_reasoning import config
from legal_ai_reasoning.clients.base_llm_client import LLMProviderError, LLMResponse
from legal_ai_reasoning.models.schemas import ErrorResponse, SummarizeRequest, SummarizeResponse
from legal_ai_reasoning.prompts.summarize_prompts import (
    SUMMARIZE_PROMPT_TEMPLATE,
    SUMMARIZE_REDUCE_TEMPLATE,
    SUMMARIZE_WITH_FOCUS_TEMPLATE,
)
from legal_ai_reasoning.utils.logging_config import safe_preview
from legal_ai_reasoning.utils.request_context import resolve_request_id

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/tools", tags=["tools"])

TOOL_NAME = "summarize"
CHUNK_THRESHOLD_CHARS = 40_000
CHUNK_SIZE = 8_000
CHUNK_OVERLAP = 200


def _length_style(length: str) -> str:
    return "brief (3-5 sentences)" if length == "brief" else "detailed (multiple paragraphs)"


def _model_tier_for_length(length: str) -> str:
    return "fast" if length == "brief" else "medium"


def _chunk_text(content: str) -> list[str]:
    if len(content) <= CHUNK_THRESHOLD_CHARS:
        return [content]

    chunks: list[str] = []
    start = 0
    while start < len(content):
        end = min(start + CHUNK_SIZE, len(content))
        chunks.append(content[start:end])
        if end >= len(content):
            break
        start = max(0, end - CHUNK_OVERLAP)
    return chunks


def _build_summarize_prompt(
    *,
    source_type: str,
    content: str,
    length: str,
    focus: str | None,
) -> str:
    length_style = _length_style(length)
    if focus:
        return SUMMARIZE_WITH_FOCUS_TEMPLATE.format(
            source_type=source_type,
            content=content,
            length_style=length_style,
            focus=focus,
        )
    return SUMMARIZE_PROMPT_TEMPLATE.format(
        source_type=source_type,
        content=content,
        length_style=length_style,
    )


def _parse_summary_payload(raw_text: str) -> dict[str, Any]:
    parsed = json.loads(raw_text)
    if not isinstance(parsed, dict):
        raise ValueError("Summarizer response must be a JSON object")
    summary = str(parsed.get("summary", "")).strip()
    key_points_raw = parsed.get("key_points") or []
    if not summary:
        raise ValueError("Summarizer response missing summary")
    if not isinstance(key_points_raw, list):
        raise ValueError("Summarizer response key_points must be a list")
    key_points = [str(item).strip() for item in key_points_raw if str(item).strip()]
    return {"summary": summary, "key_points": key_points}


async def _summarize_once(
    *,
    source_type: str,
    content: str,
    length: str,
    focus: str | None,
    request_id: str,
    chunk_index: int | None = None,
    chunk_count: int | None = None,
) -> LLMResponse:
    model_tier = _model_tier_for_length(length)
    prompt = _build_summarize_prompt(
        source_type=source_type,
        content=content,
        length=length,
        focus=focus,
    )

    if chunk_index is not None and chunk_count is not None:
        logger.info(
            "summarize_chunk_step",
            extra={
                "request_id": request_id,
                "tool_name": TOOL_NAME,
                "chunk_index": chunk_index,
                "chunk_count": chunk_count,
                "chunk_length_chars": len(content),
            },
        )

    client = config.get_llm_client()
    return await client.complete(
        prompt=prompt,
        model_tier=model_tier,
        max_tokens=1500 if length == "brief" else 2500,
        temperature=0.2,
        json_mode=True,
        request_id=request_id,
    )


async def _summarize_content(
    *,
    source_type: str,
    content: str,
    length: str,
    focus: str | None,
    request_id: str,
) -> tuple[dict[str, Any], LLMResponse, int]:
    chunks = _chunk_text(content)
    total_tokens = 0
    last_response: LLMResponse | None = None

    if len(chunks) == 1:
        last_response = await _summarize_once(
            source_type=source_type,
            content=content,
            length=length,
            focus=focus,
            request_id=request_id,
        )
        total_tokens += last_response.tokens_prompt + last_response.tokens_completion
        payload = _parse_summary_payload(last_response.text)
        return payload, last_response, total_tokens

    chunk_tasks = [
        _summarize_once(
            source_type=source_type,
            content=chunk,
            length=length,
            focus=focus,
            request_id=request_id,
            chunk_index=index + 1,
            chunk_count=len(chunks),
        )
        for index, chunk in enumerate(chunks)
    ]
    chunk_responses = await asyncio.gather(*chunk_tasks)

    chunk_summaries: list[str] = []
    for response in chunk_responses:
        total_tokens += response.tokens_prompt + response.tokens_completion
        parsed = _parse_summary_payload(response.text)
        chunk_summaries.append(parsed["summary"])

    focus_line = f"- Focus: {focus}" if focus else ""
    reduce_prompt = SUMMARIZE_REDUCE_TEMPLATE.format(
        length_style=_length_style(length),
        focus_line=focus_line,
        content="\n\n".join(
            f"Chunk {index + 1}:\n{summary}"
            for index, summary in enumerate(chunk_summaries)
        ),
    )

    client = config.get_llm_client()
    last_response = await client.complete(
        prompt=reduce_prompt,
        model_tier=_model_tier_for_length(length),
        max_tokens=2000,
        temperature=0.2,
        json_mode=True,
        request_id=request_id,
    )
    total_tokens += last_response.tokens_prompt + last_response.tokens_completion
    payload = _parse_summary_payload(last_response.text)
    return payload, last_response, total_tokens


@router.post(
    "/summarize",
    response_model=SummarizeResponse,
    responses={502: {"model": ErrorResponse}},
)
async def summarize(
    body: SummarizeRequest,
    x_request_id: str | None = Header(default=None, alias="X-Request-ID"),
) -> SummarizeResponse:
    request_id = resolve_request_id(x_request_id)
    start = time.perf_counter()

    logger.info(
        "tool_called",
        extra={
            "request_id": request_id,
            "tool_name": TOOL_NAME,
            "source_type": body.source_type,
            "length": body.length,
            "focus": body.focus,
            "content_preview": safe_preview(body.content),
            "content_length_chars": len(body.content),
        },
    )

    try:
        payload, llm_response, tokens_used = await _summarize_content(
            source_type=body.source_type,
            content=body.content,
            length=body.length,
            focus=body.focus,
            request_id=request_id,
        )
    except LLMProviderError as exc:
        logger.error(
            "tool_failed",
            extra={
                "request_id": request_id,
                "tool_name": TOOL_NAME,
                "error_type": type(exc).__name__,
                "error_message": str(exc),
            },
        )
        raise HTTPException(
            status_code=502,
            detail={
                "error": "llm_provider_error",
                "detail": str(exc),
                "request_id": request_id,
            },
        ) from exc
    except (ValueError, json.JSONDecodeError) as exc:
        logger.error(
            "tool_failed",
            extra={
                "request_id": request_id,
                "tool_name": TOOL_NAME,
                "error_type": type(exc).__name__,
                "error_message": str(exc),
            },
        )
        raise HTTPException(
            status_code=502,
            detail={
                "error": "llm_provider_error",
                "detail": str(exc),
                "request_id": request_id,
            },
        ) from exc
    except Exception as exc:
        logger.error(
            "tool_failed",
            extra={
                "request_id": request_id,
                "tool_name": TOOL_NAME,
                "error_type": type(exc).__name__,
                "error_message": str(exc),
            },
        )
        raise

    logger.info(
        "llm_provider_responded",
        extra={
            "request_id": request_id,
            "tool_name": TOOL_NAME,
            "latency_ms": llm_response.latency_ms,
            "tokens_used": tokens_used,
            "model_used": llm_response.model_used,
        },
    )

    total_latency_ms = int((time.perf_counter() - start) * 1000)
    logger.info(
        "tool_completed",
        extra={
            "request_id": request_id,
            "tool_name": TOOL_NAME,
            "total_latency_ms": total_latency_ms,
        },
    )

    return SummarizeResponse(
        summary=payload["summary"],
        key_points=payload["key_points"],
        model_used=llm_response.model_used,
        tokens_used=tokens_used,
        latency_ms=total_latency_ms,
        request_id=request_id,
    )
