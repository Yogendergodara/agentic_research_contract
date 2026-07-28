"""Schemas for index-generation state and review leases (P0)."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class IndexStateRequest(BaseModel):
    tenant_id: str = Field(..., min_length=1)


class IndexStateResponse(BaseModel):
    tenant_id: str
    active_index_generation: int
    index_fingerprint: dict[str, Any] = Field(default_factory=dict)
    index_fingerprint_hash: str = ""
    catalog_snapshot_hash: str = ""
    state: Literal["indexing", "ready", "active", "failed", "retired"] = "active"


class AcquireIndexLeaseRequest(BaseModel):
    tenant_id: str = Field(..., min_length=1)
    review_id: str = Field(..., min_length=1)
    ttl_seconds: int = Field(default=3600, ge=30, le=86_400)
    expected_index_generation: int | None = None


class IndexLeaseResponse(BaseModel):
    tenant_id: str
    review_id: str
    index_generation: int
    expires_at: datetime
    index_fingerprint_hash: str = ""
    catalog_snapshot_hash: str = ""


class HeartbeatIndexLeaseRequest(BaseModel):
    tenant_id: str = Field(..., min_length=1)
    review_id: str = Field(..., min_length=1)
    ttl_seconds: int = Field(default=3600, ge=30, le=86_400)


class ReleaseIndexLeaseRequest(BaseModel):
    tenant_id: str = Field(..., min_length=1)
    review_id: str = Field(..., min_length=1)


class BeginIndexGenerationRequest(BaseModel):
    tenant_id: str = Field(..., min_length=1)
    expected_document_count: int | None = Field(default=None, ge=0)


class MarkIndexGenerationReadyRequest(BaseModel):
    tenant_id: str = Field(..., min_length=1)
    index_generation: int = Field(..., ge=0)


class ActivateIndexGenerationRequest(BaseModel):
    tenant_id: str = Field(..., min_length=1)
    index_generation: int = Field(..., ge=0)


class RollbackIndexGenerationRequest(BaseModel):
    tenant_id: str = Field(..., min_length=1)
    index_generation: int = Field(..., ge=0)


class GarbageCollectIndexGenerationRequest(BaseModel):
    tenant_id: str = Field(..., min_length=1)
    index_generation: int = Field(..., ge=0)
    min_retention_seconds: int = Field(default=3600, ge=0, le=86_400 * 30)
