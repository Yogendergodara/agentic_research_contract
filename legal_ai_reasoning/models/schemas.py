"""Pydantic request/response models for Reasoning MCP tools."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class ErrorResponse(BaseModel):
    error: str
    detail: str | None = None
    request_id: str


class LLMCallRequest(BaseModel):
    prompt: str = Field(..., min_length=1)
    model_tier: Literal["fast", "medium", "complex"] = "medium"
    max_tokens: int = Field(default=1000, ge=1, le=32000)
    temperature: float = Field(default=0.3, ge=0.0, le=2.0)
    json_mode: bool = False


class LLMCallResponse(BaseModel):
    text: str
    tokens_prompt: int
    tokens_completion: int
    latency_ms: int
    model_used: str
    request_id: str


class SummarizeRequest(BaseModel):
    source_type: Literal["chat_history", "uploaded_document", "raw_text"]
    content: str = Field(..., min_length=1)
    length: Literal["brief", "detailed"] = "brief"
    focus: str | None = None


class SummarizeResponse(BaseModel):
    summary: str
    key_points: list[str]
    model_used: str
    tokens_used: int
    latency_ms: int
    request_id: str


class StructuredOutputRequest(BaseModel):
    prompt: str = Field(..., min_length=1)
    json_schema: dict[str, Any]
    model_tier: Literal["fast", "medium", "complex"] = "medium"


class StructuredOutputResponse(BaseModel):
    parsed: dict[str, Any] | list[Any] | None = None
    raw_text: str
    valid: bool
    validation_errors: list[str] = Field(default_factory=list)
    request_id: str


class VerifyCitationRequest(BaseModel):
    source_text: str = Field(..., min_length=1)
    citation_claim: str = Field(..., min_length=1)


class VerifyCitationResponse(BaseModel):
    verified: bool
    confidence: Literal["high", "medium", "low"]
    reasoning: str
    quoted_support: str | None = None
    request_id: str


class FlaggedClaim(BaseModel):
    claim: str
    reason: str


class DetectHallucinationRequest(BaseModel):
    generated_text: str = Field(..., min_length=1)
    source_context: str = Field(..., min_length=1)


class DetectHallucinationResponse(BaseModel):
    has_hallucination: bool
    flagged_claims: list[FlaggedClaim] = Field(default_factory=list)
    request_id: str


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    provider: str
