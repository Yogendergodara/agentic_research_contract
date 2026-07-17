"""Structured output generation and validation."""

from __future__ import annotations

import json
import logging
import time
from typing import Any

import jsonschema
from fastapi import APIRouter, Header, HTTPException

from legal_ai_reasoning import config
from legal_ai_reasoning.clients.base_llm_client import LLMProviderError
from legal_ai_reasoning.models.schemas import ErrorResponse, StructuredOutputRequest, StructuredOutputResponse
from legal_ai_reasoning.utils.logging_config import safe_preview
from legal_ai_reasoning.utils.request_context import resolve_request_id

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/tools", tags=["tools"])

TOOL_NAME = "structured_output"


def _validate_json(parsed: Any, schema: dict[str, Any]) -> list[str]:
    validator = jsonschema.Draft7Validator(schema)
    return [err.message for err in validator.iter_errors(parsed)]


def _build_schema_prompt(base_prompt: str, schema: dict[str, Any]) -> str:
    schema_text = json.dumps(schema, ensure_ascii=False)
    return (
        f"{base_prompt}\n\n"
        f"Respond ONLY with valid JSON matching this schema: {schema_text}. "
        "No prose, no markdown fences."
    )


def _build_correction_prompt(
    base_prompt: str,
    schema: dict[str, Any],
    previous_text: str,
    validation_errors: list[str],
) -> str:
    errors_text = "; ".join(validation_errors)
    return (
        f"{base_prompt}\n\n"
        f"Your previous response had these validation errors: {errors_text}.\n"
        f"Previous response:\n{previous_text}\n\n"
        f"Return corrected JSON only matching this schema: {json.dumps(schema, ensure_ascii=False)}."
    )


async def run_structured_output(
    *,
    prompt: str,
    json_schema: dict[str, Any],
    model_tier: str,
    request_id: str,
) -> StructuredOutputResponse:
    client = config.get_llm_client()
    schema_prompt = _build_schema_prompt(prompt, json_schema)

    logger.debug(
        "calling_llm_provider",
        extra={
            "request_id": request_id,
            "tool_name": TOOL_NAME,
            "model_tier": model_tier,
            "provider": config.LLM_PROVIDER,
        },
    )

    try:
        first = await client.complete(
            prompt=schema_prompt,
            model_tier=model_tier,
            max_tokens=2000,
            temperature=0.1,
            json_mode=True,
            request_id=request_id,
        )
    except LLMProviderError as exc:
        raise HTTPException(
            status_code=502,
            detail={
                "error": "llm_provider_error",
                "detail": str(exc),
                "request_id": request_id,
            },
        ) from exc

    raw_text = first.text
    parsed: Any = None
    validation_errors: list[str] = []

    try:
        parsed = json.loads(raw_text)
        validation_errors = _validate_json(parsed, json_schema)
    except json.JSONDecodeError as exc:
        validation_errors = [f"Invalid JSON: {exc.msg}"]

    if not validation_errors:
        return StructuredOutputResponse(
            parsed=parsed,
            raw_text=raw_text,
            valid=True,
            validation_errors=[],
            request_id=request_id,
        )

    correction_prompt = _build_correction_prompt(
        prompt, json_schema, raw_text, validation_errors
    )
    try:
        second = await client.complete(
            prompt=correction_prompt,
            model_tier=model_tier,
            max_tokens=2000,
            temperature=0.0,
            json_mode=True,
            request_id=request_id,
        )
    except LLMProviderError as exc:
        raise HTTPException(
            status_code=502,
            detail={
                "error": "llm_provider_error",
                "detail": str(exc),
                "request_id": request_id,
            },
        ) from exc

    raw_text = second.text
    try:
        parsed = json.loads(raw_text)
        validation_errors = _validate_json(parsed, json_schema)
    except json.JSONDecodeError as exc:
        validation_errors = [f"Invalid JSON: {exc.msg}"]

    return StructuredOutputResponse(
        parsed=parsed if not validation_errors else None,
        raw_text=raw_text,
        valid=not validation_errors,
        validation_errors=validation_errors,
        request_id=request_id,
    )


@router.post(
    "/structured_output",
    response_model=StructuredOutputResponse,
    responses={502: {"model": ErrorResponse}},
)
async def structured_output(
    body: StructuredOutputRequest,
    x_request_id: str | None = Header(default=None, alias="X-Request-ID"),
) -> StructuredOutputResponse:
    request_id = resolve_request_id(x_request_id)
    start = time.perf_counter()

    logger.info(
        "tool_called",
        extra={
            "request_id": request_id,
            "tool_name": TOOL_NAME,
            "model_tier": body.model_tier,
            "prompt_preview": safe_preview(body.prompt),
            "schema_keys": list(body.json_schema.keys()),
        },
    )

    result = await run_structured_output(
        prompt=body.prompt,
        json_schema=body.json_schema,
        model_tier=body.model_tier,
        request_id=request_id,
    )

    total_latency_ms = int((time.perf_counter() - start) * 1000)
    logger.info(
        "tool_completed",
        extra={
            "request_id": request_id,
            "tool_name": TOOL_NAME,
            "total_latency_ms": total_latency_ms,
            "valid": result.valid,
        },
    )
    return result
