"""POST /tools/llm_call"""

from __future__ import annotations

import logging
import time

from fastapi import APIRouter, Header, HTTPException

from legal_ai_reasoning import config
from legal_ai_reasoning.clients.base_llm_client import LLMProviderError
from legal_ai_reasoning.models.schemas import ErrorResponse, LLMCallRequest, LLMCallResponse
from legal_ai_reasoning.utils.request_context import resolve_request_id

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/tools", tags=["tools"])

TOOL_NAME = "llm_call"


@router.post(
    "/llm_call",
    response_model=LLMCallResponse,
    responses={502: {"model": ErrorResponse}},
)
async def llm_call(
    body: LLMCallRequest,
    x_request_id: str | None = Header(default=None, alias="X-Request-ID"),
) -> LLMCallResponse:
    request_id = resolve_request_id(x_request_id)
    start = time.perf_counter()

    logger.info(
        "tool_called",
        extra={
            "request_id": request_id,
            "tool_name": TOOL_NAME,
            "model_tier": body.model_tier,
            "max_tokens": body.max_tokens,
            "temperature": body.temperature,
            "json_mode": body.json_mode,
            "prompt_length_chars": len(body.prompt),
        },
    )

    client = config.get_llm_client()
    logger.debug(
        "calling_llm_provider",
        extra={
            "request_id": request_id,
            "tool_name": TOOL_NAME,
            "model_tier": body.model_tier,
            "provider": config.LLM_PROVIDER,
        },
    )

    try:
        response = await client.complete(
            prompt=body.prompt,
            model_tier=body.model_tier,
            max_tokens=body.max_tokens,
            temperature=body.temperature,
            json_mode=body.json_mode,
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
            "latency_ms": response.latency_ms,
            "tokens_used": response.tokens_prompt + response.tokens_completion,
            "model_used": response.model_used,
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

    return LLMCallResponse(
        text=response.text,
        tokens_prompt=response.tokens_prompt,
        tokens_completion=response.tokens_completion,
        latency_ms=response.latency_ms,
        model_used=response.model_used,
        request_id=request_id,
    )
