"""POST /tools/detect_hallucination"""

from __future__ import annotations

import json
import logging
import time

from fastapi import APIRouter, Header, HTTPException

from legal_ai_reasoning.models.schemas import (
    DetectHallucinationRequest,
    DetectHallucinationResponse,
    ErrorResponse,
    FlaggedClaim,
)
from legal_ai_reasoning.prompts.hallucination_prompts import (
    DETECT_HALLUCINATION_PROMPT,
    DETECT_HALLUCINATION_SCHEMA,
)
from legal_ai_reasoning.tools.structured_output import run_structured_output
from legal_ai_reasoning.utils.logging_config import safe_preview
from legal_ai_reasoning.utils.request_context import resolve_request_id

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/tools", tags=["tools"])

TOOL_NAME = "detect_hallucination"
MODEL_TIER = "medium"


@router.post(
    "/detect_hallucination",
    response_model=DetectHallucinationResponse,
    responses={502: {"model": ErrorResponse}},
)
async def detect_hallucination(
    body: DetectHallucinationRequest,
    x_request_id: str | None = Header(default=None, alias="X-Request-ID"),
) -> DetectHallucinationResponse:
    request_id = resolve_request_id(x_request_id)
    start = time.perf_counter()

    logger.info(
        "tool_called",
        extra={
            "request_id": request_id,
            "tool_name": TOOL_NAME,
            "generated_text_preview": safe_preview(body.generated_text),
            "generated_text_length_chars": len(body.generated_text),
            "source_context_preview": safe_preview(body.source_context),
            "source_context_length_chars": len(body.source_context),
        },
    )

    prompt = DETECT_HALLUCINATION_PROMPT.format(
        json_schema=json.dumps(DETECT_HALLUCINATION_SCHEMA, ensure_ascii=False),
        generated_text=body.generated_text,
        source_context=body.source_context,
    )

    result = await run_structured_output(
        prompt=prompt,
        json_schema=DETECT_HALLUCINATION_SCHEMA,
        model_tier=MODEL_TIER,
        request_id=request_id,
    )

    if not result.valid or not isinstance(result.parsed, dict):
        logger.error(
            "tool_failed",
            extra={
                "request_id": request_id,
                "tool_name": TOOL_NAME,
                "error_type": "ValidationError",
                "error_message": "; ".join(result.validation_errors),
            },
        )
        raise HTTPException(
            status_code=502,
            detail={
                "error": "llm_provider_error",
                "detail": "Hallucination detector returned invalid structured output",
                "request_id": request_id,
            },
        )

    flagged_raw = result.parsed.get("flagged_claims") or []
    flagged_claims = [
        FlaggedClaim(
            claim=str(item.get("claim", "")).strip(),
            reason=str(item.get("reason", "")).strip(),
        )
        for item in flagged_raw
        if isinstance(item, dict) and str(item.get("claim", "")).strip()
    ]
    has_hallucination = bool(result.parsed.get("has_hallucination", False))

    total_latency_ms = int((time.perf_counter() - start) * 1000)
    logger.info(
        "tool_completed",
        extra={
            "request_id": request_id,
            "tool_name": TOOL_NAME,
            "total_latency_ms": total_latency_ms,
            "has_hallucination": has_hallucination,
            "flagged_claim_count": len(flagged_claims),
        },
    )

    return DetectHallucinationResponse(
        has_hallucination=has_hallucination,
        flagged_claims=flagged_claims,
        request_id=request_id,
    )
