"""POST /tools/verify_citation"""

from __future__ import annotations

import json
import logging
import time
from typing import Any

from fastapi import APIRouter, Header, HTTPException

from legal_ai_reasoning import config
from legal_ai_reasoning.clients.base_llm_client import LLMProviderError
from legal_ai_reasoning.models.schemas import ErrorResponse, VerifyCitationRequest, VerifyCitationResponse
from legal_ai_reasoning.prompts.verification_prompts import VERIFY_CITATION_PROMPT
from legal_ai_reasoning.utils.logging_config import safe_preview
from legal_ai_reasoning.utils.request_context import resolve_request_id

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/tools", tags=["tools"])

TOOL_NAME = "verify_citation"
MODEL_TIER = "fast"


def _parse_verification_response(raw_text: str) -> dict[str, Any]:
    try:
        parsed = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Verifier returned invalid JSON: {exc.msg}") from exc

    if not isinstance(parsed, dict):
        raise ValueError("Verifier response must be a JSON object")

    required = {"verified", "confidence", "reasoning", "quoted_support"}
    missing = required - set(parsed.keys())
    if missing:
        raise ValueError(f"Verifier response missing fields: {sorted(missing)}")

    confidence = str(parsed["confidence"]).lower()
    if confidence not in {"high", "medium", "low"}:
        raise ValueError(f"Invalid confidence value: {parsed['confidence']}")

    verified = bool(parsed["verified"])
    quoted_support = parsed.get("quoted_support")
    if verified and not quoted_support:
        raise ValueError("verified=true requires quoted_support from source text")

    if not verified:
        quoted_support = None

    return {
        "verified": verified,
        "confidence": confidence,
        "reasoning": str(parsed["reasoning"]).strip(),
        "quoted_support": quoted_support,
    }


@router.post(
    "/verify_citation",
    response_model=VerifyCitationResponse,
    responses={502: {"model": ErrorResponse}},
)
async def verify_citation(
    body: VerifyCitationRequest,
    x_request_id: str | None = Header(default=None, alias="X-Request-ID"),
) -> VerifyCitationResponse:
    request_id = resolve_request_id(x_request_id)
    start = time.perf_counter()

    logger.info(
        "tool_called",
        extra={
            "request_id": request_id,
            "tool_name": TOOL_NAME,
            "source_text_preview": safe_preview(body.source_text),
            "source_text_length_chars": len(body.source_text),
            "citation_claim_preview": safe_preview(body.citation_claim),
        },
    )

    prompt = VERIFY_CITATION_PROMPT.format(
        citation_claim=body.citation_claim,
        source_text=body.source_text,
    )

    client = config.get_llm_client()
    logger.debug(
        "calling_llm_provider",
        extra={
            "request_id": request_id,
            "tool_name": TOOL_NAME,
            "model_tier": MODEL_TIER,
            "provider": config.LLM_PROVIDER,
        },
    )

    try:
        llm_response = await client.complete(
            prompt=prompt,
            model_tier=MODEL_TIER,
            max_tokens=600,
            temperature=0.0,
            json_mode=True,
            request_id=request_id,
        )
        parsed = _parse_verification_response(llm_response.text)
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
    except ValueError as exc:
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
            "tokens_used": llm_response.tokens_prompt + llm_response.tokens_completion,
            "model_used": llm_response.model_used,
            "verified": parsed["verified"],
            "confidence": parsed["confidence"],
        },
    )

    total_latency_ms = int((time.perf_counter() - start) * 1000)
    logger.info(
        "tool_completed",
        extra={
            "request_id": request_id,
            "tool_name": TOOL_NAME,
            "total_latency_ms": total_latency_ms,
            "verified": parsed["verified"],
            "confidence": parsed["confidence"],
        },
    )

    return VerifyCitationResponse(
        verified=parsed["verified"],
        confidence=parsed["confidence"],
        reasoning=parsed["reasoning"],
        quoted_support=parsed["quoted_support"],
        request_id=request_id,
    )
