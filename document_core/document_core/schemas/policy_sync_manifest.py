"""Governed policy sync manifest (P0-7 / Phase A SYNC-1)."""

from __future__ import annotations

import hashlib
import re
from datetime import date
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_validator


class PolicySyncManifest(BaseModel):
    document_id: UUID | None = None
    policy_ref: str = Field(..., min_length=1)
    title: str = Field(..., min_length=1)
    title_aliases: list[str] = Field(default_factory=list)
    text: str = Field(..., min_length=1)
    expected_categories: list[str] = Field(default_factory=list)
    catalog_profile_hint: str | None = None
    provenance: str = Field(..., min_length=1)
    source_checksum: str = Field(..., min_length=1)
    approved_by: str = Field(..., min_length=1)
    approved_date: date
    ingest_path: Literal["fixture", "mcp_sync", "product_upload"]
    golden_clauses: list[str] = Field(default_factory=list)
    negative_clauses: list[str] = Field(default_factory=list)
    corpus_version: str = Field(..., min_length=1)
    policy_effective_date: date | None = None

    @field_validator("policy_ref", "title", "provenance", "approved_by", "corpus_version")
    @classmethod
    def _strip_required(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("field must be non-empty")
        return cleaned

    @field_validator("source_checksum")
    @classmethod
    def _normalize_checksum(cls, value: str) -> str:
        cleaned = value.strip().lower()
        if not cleaned:
            raise ValueError("source_checksum must be non-empty")
        return cleaned

    @model_validator(mode="after")
    def _governed_minimum(self) -> PolicySyncManifest:
        if len(self.golden_clauses) < 1:
            raise ValueError("governed manifest requires golden_clauses>=1")
        empty_goldens = [c for c in self.golden_clauses if not str(c).strip()]
        if empty_goldens:
            raise ValueError("golden_clauses entries must be non-empty")
        return self


_HEX_SHA256 = re.compile(r"^[0-9a-f]{64}$")


def compute_source_checksum(text: str) -> str:
    """Canonical checksum for policy body text (sha256 hex)."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def validate_manifest_checksum(manifest: PolicySyncManifest, *, strict: bool = True) -> None:
    """Reject checksum mismatch when checksum looks like sha256 hex."""
    expected = compute_source_checksum(manifest.text)
    provided = manifest.source_checksum.strip().lower()
    if _HEX_SHA256.match(provided):
        if provided != expected:
            raise ValueError(
                f"source_checksum mismatch for policy_ref={manifest.policy_ref!r}: "
                f"manifest={provided[:12]}… computed={expected[:12]}…"
            )
        return
    if strict:
        raise ValueError(
            f"source_checksum must be sha256 hex for policy_ref={manifest.policy_ref!r}"
        )


def manifest_to_sync_input(manifest: PolicySyncManifest):
    """Convert governed manifest into legacy PolicySyncInput + attach manifest."""
    from document_core.schemas.policy_sync import PolicySyncInput

    return PolicySyncInput(
        document_id=manifest.document_id,
        policy_ref=manifest.policy_ref,
        title=manifest.title,
        text=manifest.text,
        manifest=manifest,
    )
