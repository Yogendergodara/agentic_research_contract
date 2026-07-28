"""Schemas for batch policy sync (Java → document-mcp).

Phase A SYNC-1: dual API — legacy bare PolicySyncInput remains valid;
governed path attaches PolicySyncManifest and optional require_manifest.
"""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

from document_core.schemas.policy_sync_manifest import PolicySyncManifest


class PolicySyncInput(BaseModel):
    document_id: UUID | None = None
    policy_ref: str | None = None
    title: str = Field(..., min_length=1)
    text: str = Field(..., min_length=1)
    # Optional narrow synonyms for catalog alias match (B4). Not a coverage claim.
    title_aliases: list[str] = Field(default_factory=list)
    # Optional governed sidecar (Phase A). Legacy callers omit this.
    manifest: PolicySyncManifest | None = None


class TagQualitySummary(BaseModel):
    section_count: int = 0
    tag_distribution: dict[str, int] = Field(default_factory=dict)
    broad_only_section_count: int = 0
    broad_only_section_pct: float = 0.0
    uniform_stamp: bool = False
    dominant_tag_signature: list[str] = Field(default_factory=list)
    dominant_signature_pct: float = 0.0
    tagger_broad_fallback_count: int = 0


class SyncPoliciesRequest(BaseModel):
    tenant_id: str = Field(..., min_length=1)
    policies: list[PolicySyncInput] = Field(default_factory=list)
    # Alternate governed entrypoint: manifests alone (converted to policies).
    manifests: list[PolicySyncManifest] = Field(default_factory=list)
    replace_policies: bool = False
    activate: bool = Field(
        default=True,
        description=(
            "After a successful generation build, atomically activate the new generation. "
            "Phase A experiments must pass activate=False until A5 gates pass."
        ),
    )
    require_manifest: bool = Field(
        default=False,
        description=(
            "When true, every policy must carry a valid PolicySyncManifest. "
            "Use only on allowlisted eval/governed tenants — never force globally day one."
        ),
    )
    source: str = "java-sync"

    @model_validator(mode="after")
    def _normalize_policies_and_manifests(self) -> SyncPoliciesRequest:
        from document_core.schemas.policy_sync_manifest import manifest_to_sync_input

        if self.manifests:
            merged = list(self.policies)
            merged.extend(manifest_to_sync_input(m) for m in self.manifests)
            self.policies = merged
            self.manifests = []
        if not self.policies:
            raise ValueError("sync requires at least one policy or manifest")
        return self


class PolicySyncResult(BaseModel):
    kind: Literal["policy"] = "policy"
    policy_ref: str
    document_id: str
    title: str
    index_status_after: Literal["indexed"] = "indexed"
    parent_count: int
    structure_confidence: str
    categories: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    skipped: bool = False
    auto_tagged: bool = True
    tagger: str = "llm"
    tag_quality: TagQualitySummary | None = None
    governed: bool = False
    corpus_version: str | None = None


class SyncPoliciesPreflight(BaseModel):
    policies_synced: int
    tombstoned_count: int
    duplicate_primary_categories: list[str] = Field(default_factory=list)
    weak_tag_count: int = 0
    weak_tag_policies: list[str] = Field(default_factory=list)
    index_generation: int | None = None
    previous_index_generation: int | None = None
    activated: bool = False
    cutover_mode: Literal["generation", "legacy_inplace"] = "generation"
    require_manifest: bool = False
    governed_policy_count: int = 0


class SyncPoliciesResponse(BaseModel):
    tenant_id: str
    policies: list[PolicySyncResult]
    tombstoned_policy_refs: list[str] = Field(default_factory=list)
    index_generation: int | None = None
    previous_index_generation: int | None = None
    activated: bool = False
    preflight: SyncPoliciesPreflight
