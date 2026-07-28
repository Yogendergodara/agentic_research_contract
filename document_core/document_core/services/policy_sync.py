"""Batch policy sync — register, chunk, index (Java / external catalog ingest)."""

from __future__ import annotations

import logging
import re
from typing import Any
from uuid import UUID

from document_core.config import get_settings
from document_core.schemas.chunk import DocumentKind, IngestRequest, ListSectionsRequest
from document_core.schemas.policy_sync import (
    PolicySyncInput,
    PolicySyncResult,
    SyncPoliciesPreflight,
    SyncPoliciesRequest,
    SyncPoliciesResponse,
    TagQualitySummary,
)
from document_core.schemas.policy_sync_manifest import validate_manifest_checksum
from document_core.schemas.registry import (
    DeletePolicyRequest,
    ListPolicyRegistryRequest,
    PolicyRegistryRecord,
    RegisterPolicyRequest,
)
from document_core.schemas.taxonomy import normalize_categories
from document_core.services.document_tag_priors import assess_policy_tag_quality
from document_core.services.index_fingerprint import (
    build_index_fingerprint,
    corpus_manifest_hash_from_policies,
    material_fingerprint_delta,
)
from document_core.services.index_generation import (
    IndexGenerationError,
    activate_generation,
    begin_indexing_generation,
    clone_generation_data,
    ensure_legacy_active_generation,
    mark_generation_failed,
    mark_generation_ready,
)
from document_core.services.ingest import ingest_document
from document_core.services.tag_quality_metrics import compute_tag_quality_metrics
from document_core.services.registry import stable_policy_document_id
from document_core.services.registry_async import (
    delete_policy_async,
    get_policy_by_ref_async,
    list_policy_registry_async,
    register_policy_async,
)
from document_core.services.search import list_sections
from document_core.store.memory_store import get_store
from document_core.store.protocol import DocumentStore

logger = logging.getLogger(__name__)


def _is_weak_tag_warning(warning: str) -> bool:
    return (
        "weak_tags" in warning
        or "tagger=keyword" in warning
        or warning.startswith("unexpected_tags:")
        or warning.startswith("broad_only_sections:")
        or warning.startswith("over_stamp:")
        or warning.startswith("broad_fallback_heavy:")
    )


def slug_policy_ref(prefix: str, title: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", (title or prefix).lower()).strip("-")
    return f"{prefix}-{slug}"[:96] or prefix


def sections_to_raw_text(sections: list[dict[str, Any]]) -> str:
    """Flatten structured sections into one document string (dev fixtures only)."""
    parts: list[str] = []
    for section in sections:
        title = str(section.get("title") or "").strip()
        text = str(section.get("text") or "").strip()
        if not text:
            continue
        if title:
            parts.append(f"{title}\n{text}")
        else:
            parts.append(text)
    return "\n\n".join(parts)


async def tombstone_tenant_policies(
    tenant_id: str,
    *,
    store: DocumentStore | None = None,
) -> list[str]:
    """Delete all indexed policies for a tenant (legacy admin path; not used by cutover sync)."""
    _ = store
    refs: list[str] = []
    registry = await list_policy_registry_async(
        ListPolicyRegistryRequest(tenant_id=tenant_id, kind="policy"),
    )
    for entry in registry.policies:
        ref = entry.policy_ref
        if not ref:
            continue
        await delete_policy_async(DeletePolicyRequest(tenant_id=tenant_id, policy_ref=ref))
        refs.append(ref)
    return refs


def resolve_policy_identity(
    tenant_id: str,
    policy: PolicySyncInput,
    *,
    index: int,
) -> tuple[str, UUID]:
    """Internal policy_ref + document_id (Java sends document_id only)."""
    explicit_ref = (policy.policy_ref or "").strip()
    if explicit_ref:
        doc_id = policy.document_id or stable_policy_document_id(tenant_id, explicit_ref)
        if not isinstance(doc_id, UUID):
            doc_id = UUID(str(doc_id))
        return explicit_ref, doc_id
    if policy.document_id is not None:
        return str(policy.document_id), policy.document_id
    policy_ref = slug_policy_ref(f"playbook-{index}", policy.title or f"policy-{index}")
    return policy_ref, stable_policy_document_id(tenant_id, policy_ref)


async def _existing_registry_record(
    tenant_id: str,
    *,
    document_id: UUID,
    policy_ref: str,
    store: DocumentStore | None,
    expected_index_generation: int | None = None,
) -> PolicyRegistryRecord | None:
    doc_store = store or get_store()
    if hasattr(doc_store, "get_policy_registry_by_document_id_async"):
        existing = await doc_store.get_policy_registry_by_document_id_async(
            tenant_id,
            document_id,
            expected_index_generation=expected_index_generation,
        )
    else:
        import asyncio

        kwargs: dict[str, Any] = {}
        if expected_index_generation is not None:
            kwargs["expected_index_generation"] = expected_index_generation
        try:
            existing = await asyncio.to_thread(
                doc_store.get_policy_registry_by_document_id,
                tenant_id,
                document_id,
                **kwargs,
            )
        except TypeError:
            existing = await asyncio.to_thread(
                doc_store.get_policy_registry_by_document_id,
                tenant_id,
                document_id,
            )
    if existing is not None:
        return existing
    return await get_policy_by_ref_async(
        tenant_id,
        policy_ref,
        expected_index_generation=expected_index_generation,
    )


def _tenant_requires_manifest(tenant_id: str, request_flag: bool) -> bool:
    if request_flag:
        return True
    settings = get_settings()
    allowlist = {
        part.strip()
        for part in str(settings.policy_sync_require_manifest_tenants or "").split(",")
        if part.strip()
    }
    return tenant_id in allowlist


def enforce_sync_manifest_policy(request: SyncPoliciesRequest) -> None:
    """Fail closed when governed sync is required; never invent policy text."""
    required = _tenant_requires_manifest(request.tenant_id, request.require_manifest)
    if not required:
        # Still validate any attached manifests so bad governed payloads cannot sneak in.
        for policy in request.policies:
            if policy.manifest is not None:
                validate_manifest_checksum(policy.manifest, strict=True)
        return
    missing = [
        (policy.policy_ref or policy.title)
        for policy in request.policies
        if policy.manifest is None
    ]
    if missing:
        raise ValueError(
            "require_manifest=true (or tenant allowlisted) but policies lack manifests: "
            + ", ".join(missing[:8])
        )
    for policy in request.policies:
        assert policy.manifest is not None
        validate_manifest_checksum(policy.manifest, strict=True)
        if policy.title.strip() != policy.manifest.title.strip():
            raise ValueError(
                f"policy title does not match manifest for policy_ref={policy.manifest.policy_ref!r}"
            )
        if policy.text != policy.manifest.text:
            raise ValueError(
                f"policy text does not match manifest for policy_ref={policy.manifest.policy_ref!r}"
            )


def _manifest_metadata(policy: PolicySyncInput) -> dict[str, Any]:
    manifest = policy.manifest
    if manifest is None:
        return {}
    return {
        "governed": True,
        "provenance": manifest.provenance,
        "source_checksum": manifest.source_checksum,
        "approved_by": manifest.approved_by,
        "approved_date": manifest.approved_date.isoformat(),
        "ingest_path": manifest.ingest_path,
        "corpus_version": manifest.corpus_version,
        "expected_categories": list(manifest.expected_categories),
        "title_aliases": list(manifest.title_aliases),
        "catalog_profile_hint": manifest.catalog_profile_hint,
        "golden_clauses": list(manifest.golden_clauses),
        "negative_clauses": list(manifest.negative_clauses),
        "policy_effective_date": (
            manifest.policy_effective_date.isoformat()
            if manifest.policy_effective_date
            else None
        ),
    }


async def ingest_policy_structured(
    *,
    tenant_id: str,
    policy: PolicySyncInput,
    index: int = 1,
    source: str = "java-sync",
    store: DocumentStore | None = None,
    target_index_generation: int | None = None,
    allow_destructive_replace: bool = False,
) -> PolicySyncResult:
    """Register one policy, chunk/index it, return sync result."""
    policy_ref, document_id = resolve_policy_identity(tenant_id, policy, index=index)
    meta: dict[str, Any] = {"source": source, "policy_ref": policy_ref}
    meta.update(_manifest_metadata(policy))
    # Prefer explicit PolicySyncInput aliases; manifest aliases already in meta.
    if policy.title_aliases:
        from document_core.services.catalog_alias_merge import normalize_alias_list

        existing = list(meta.get("title_aliases") or [])
        meta["title_aliases"] = normalize_alias_list([*existing, *policy.title_aliases])

    existing = await _existing_registry_record(
        tenant_id,
        document_id=document_id,
        policy_ref=policy_ref,
        store=store,
        expected_index_generation=target_index_generation,
    )
    # Destructive delete is only for the legacy in-place path. Generation cutover
    # writes into an indexing generation and must leave prior generations intact.
    if existing is not None and allow_destructive_replace and target_index_generation is None:
        await delete_policy_async(
            DeletePolicyRequest(tenant_id=tenant_id, policy_ref=existing.policy_ref)
        )

    await register_policy_async(
        RegisterPolicyRequest(
            tenant_id=tenant_id,
            policy_ref=policy_ref,
            title=policy.title,
            document_id=document_id,
            source=source,
            metadata=meta,
        )
    )

    ingest = IngestRequest(
        tenant_id=tenant_id,
        document_id=document_id,
        title=policy.title,
        kind=DocumentKind.POLICY,
        text=policy.text,
        metadata=meta,
        target_index_generation=target_index_generation,
    )

    result = await ingest_document(ingest, store=store)
    record = await get_policy_by_ref_async(
        tenant_id,
        policy_ref,
        expected_index_generation=target_index_generation,
    )
    cats: list[str] = []
    tagger = "keyword"
    broad_fallback_count = 0
    if record is not None:
        meta = record.metadata or {}
        cats = normalize_categories(meta.get("categories"))
        tagger = str(meta.get("tagger") or tagger)
        broad_fallback_count = int(meta.get("tagger_broad_fallback_count") or 0)

    indexed_sections = await list_sections(
        ListSectionsRequest(
            tenant_id=tenant_id,
            document_id=document_id,
            kind=DocumentKind.POLICY,
            expected_index_generation=target_index_generation,
        ),
        store=store,
    )
    section_cats = [
        normalize_categories((section.metadata or {}).get("categories"))
        for section in indexed_sections
    ]
    cfg = get_settings()
    metrics = compute_tag_quality_metrics(
        section_cats,
        uniform_stamp_threshold=cfg.tag_quality_uniform_stamp_threshold,
        tagger_broad_fallback_count=broad_fallback_count,
    )
    tag_warnings = assess_policy_tag_quality(
        document_title=policy.title,
        section_categories=section_cats,
        tagger=tagger,
        document_union=cats,
        tagger_broad_fallback_count=broad_fallback_count,
    )
    merged_warnings = list(result.warnings or []) + tag_warnings
    tag_quality = TagQualitySummary(
        section_count=metrics.section_count,
        tag_distribution=metrics.tag_distribution,
        broad_only_section_count=metrics.broad_only_section_count,
        broad_only_section_pct=metrics.broad_only_section_pct,
        uniform_stamp=metrics.uniform_stamp,
        dominant_tag_signature=list(metrics.dominant_tag_signature),
        dominant_signature_pct=metrics.dominant_signature_pct,
        tagger_broad_fallback_count=metrics.tagger_broad_fallback_count,
    )

    return PolicySyncResult(
        policy_ref=policy_ref,
        document_id=str(document_id),
        title=policy.title,
        parent_count=result.parent_count,
        structure_confidence=str(result.structure_confidence.value),
        categories=cats,
        warnings=merged_warnings,
        auto_tagged=True,
        tagger=tagger,
        tag_quality=tag_quality,
        governed=policy.manifest is not None,
        corpus_version=(
            policy.manifest.corpus_version if policy.manifest is not None else None
        ),
    )


def policy_sync_input_from_dict(raw: dict[str, Any]) -> PolicySyncInput:
    """Build PolicySyncInput from loose dict (dev fixtures flatten sections → text)."""
    text = str(raw.get("text") or "").strip()
    if not text and raw.get("sections"):
        text = sections_to_raw_text(list(raw.get("sections") or []))
    doc_id_raw = raw.get("document_id")
    document_id = None
    if doc_id_raw:
        document_id = doc_id_raw if isinstance(doc_id_raw, UUID) else UUID(str(doc_id_raw).strip())
    policy_ref = str(raw.get("policy_ref") or "").strip() or None
    aliases = [
        str(a).strip()
        for a in (raw.get("title_aliases") or [])
        if str(a).strip()
    ]
    return PolicySyncInput(
        document_id=document_id,
        policy_ref=policy_ref,
        title=str(raw.get("title") or "Policy"),
        text=text,
        title_aliases=aliases,
    )


def _store_engine(store: DocumentStore):
    engine = getattr(store, "engine", None) or getattr(store, "_engine", None)
    if engine is None:
        raise IndexGenerationError("generation cutover requires a SQL-backed document store")
    return engine


async def _sync_policies_generation_cutover(
    request: SyncPoliciesRequest,
    *,
    store: DocumentStore,
) -> SyncPoliciesResponse:
    """Build a new index generation and optionally activate it (non-destructive to N)."""
    settings = get_settings()
    engine = _store_engine(store)
    with engine.begin() as conn:
        previous = ensure_legacy_active_generation(conn, request.tenant_id)
        previous_generation = previous.index_generation
        expected_count = len(request.policies) if request.replace_policies else None
        manifest_hash = corpus_manifest_hash_from_policies(list(request.policies))
        governed = _tenant_requires_manifest(
            request.tenant_id, request.require_manifest
        ) or any(p.manifest is not None for p in request.policies)
        if governed and not manifest_hash:
            raise ValueError(
                "governed sync requires non-empty corpus_manifest_hash "
                "(attach PolicySyncManifest on policies)"
            )
        next_fp = build_index_fingerprint(corpus_manifest_hash=manifest_hash)
        material_delta = material_fingerprint_delta(previous.fingerprint, next_fp)
        if material_delta and not request.replace_policies:
            keys = sorted(material_delta.keys())
            if settings.index_sync_require_replace_on_material_delta:
                raise IndexGenerationError(
                    "material fingerprint changed vs active generation; "
                    f"delta={keys}. Set replace_policies=True for a full rebuild "
                    "(INDEX_CUTOVER_RUNBOOK.md)."
                )
            logger.warning(
                "index_sync_material_delta_without_replace tenant=%s delta=%s "
                "— clone may stamp a fingerprint lie; prefer replace_policies=True",
                request.tenant_id,
                keys,
            )
        indexing = begin_indexing_generation(
            conn,
            request.tenant_id,
            fingerprint={**next_fp},
            expected_document_count=expected_count,
        )
        target_generation = indexing.index_generation
        if not request.replace_policies:
            clone_generation_data(
                conn,
                tenant_id=request.tenant_id,
                source_generation=previous_generation,
                target_generation=target_generation,
            )

    results: list[PolicySyncResult] = []
    activated = False
    try:
        for index, policy in enumerate(request.policies, start=1):
            results.append(
                await ingest_policy_structured(
                    tenant_id=request.tenant_id,
                    policy=policy,
                    index=index,
                    source=request.source,
                    store=store,
                    target_index_generation=target_generation,
                    allow_destructive_replace=False,
                )
            )
        with engine.begin() as conn:
            mark_generation_ready(conn, request.tenant_id, target_generation)
            if request.activate:
                activate_generation(conn, request.tenant_id, target_generation)
                activated = True
    except Exception:
        try:
            with engine.begin() as conn:
                mark_generation_failed(conn, request.tenant_id, target_generation)
        except Exception as mark_exc:  # noqa: BLE001
            logger.warning(
                "failed to mark generation failed tenant=%s generation=%s: %s",
                request.tenant_id,
                target_generation,
                mark_exc,
            )
        raise

    primaries = [p.categories[0] for p in results if p.categories]
    dupes = sorted({c for c in primaries if primaries.count(c) > 1})
    weak_tag_policies = [
        p.title or p.policy_ref
        for p in results
        if any(_is_weak_tag_warning(w) for w in (p.warnings or []))
    ]

    return SyncPoliciesResponse(
        tenant_id=request.tenant_id,
        policies=results,
        tombstoned_policy_refs=[],
        index_generation=target_generation,
        previous_index_generation=previous_generation,
        activated=activated,
        preflight=SyncPoliciesPreflight(
            policies_synced=len(results),
            tombstoned_count=0,
            duplicate_primary_categories=dupes,
            weak_tag_count=len(weak_tag_policies),
            weak_tag_policies=weak_tag_policies,
            index_generation=target_generation,
            previous_index_generation=previous_generation,
            activated=activated,
            cutover_mode="generation",
            require_manifest=_tenant_requires_manifest(
                request.tenant_id, request.require_manifest
            ),
            governed_policy_count=sum(1 for p in results if p.governed),
        ),
    )


async def sync_policies(
    request: SyncPoliciesRequest,
    *,
    store: DocumentStore | None = None,
) -> SyncPoliciesResponse:
    """Index a batch of tenant playbooks via non-destructive generation cutover."""
    enforce_sync_manifest_policy(request)
    doc_store = store or get_store()
    if getattr(doc_store, "engine", None) is None and getattr(doc_store, "_engine", None) is None:
        # Memory/dev stores cannot hold N/N-1; keep a narrow legacy path.
        return await _sync_policies_legacy_inplace(request, store=doc_store)
    return await _sync_policies_generation_cutover(request, store=doc_store)


async def _sync_policies_legacy_inplace(
    request: SyncPoliciesRequest,
    *,
    store: DocumentStore,
) -> SyncPoliciesResponse:
    tombstoned: list[str] = []
    if request.replace_policies:
        tombstoned = await tombstone_tenant_policies(request.tenant_id, store=store)

    results: list[PolicySyncResult] = []
    for index, policy in enumerate(request.policies, start=1):
        results.append(
            await ingest_policy_structured(
                tenant_id=request.tenant_id,
                policy=policy,
                index=index,
                source=request.source,
                store=store,
                allow_destructive_replace=True,
            )
        )

    primaries = [p.categories[0] for p in results if p.categories]
    dupes = sorted({c for c in primaries if primaries.count(c) > 1})
    weak_tag_policies = [
        p.title or p.policy_ref
        for p in results
        if any(_is_weak_tag_warning(w) for w in (p.warnings or []))
    ]

    return SyncPoliciesResponse(
        tenant_id=request.tenant_id,
        policies=results,
        tombstoned_policy_refs=tombstoned,
        index_generation=None,
        previous_index_generation=None,
        activated=False,
        preflight=SyncPoliciesPreflight(
            policies_synced=len(results),
            tombstoned_count=len(tombstoned),
            duplicate_primary_categories=dupes,
            weak_tag_count=len(weak_tag_policies),
            weak_tag_policies=weak_tag_policies,
            cutover_mode="legacy_inplace",
            require_manifest=_tenant_requires_manifest(
                request.tenant_id, request.require_manifest
            ),
            governed_policy_count=sum(1 for p in results if p.governed),
        ),
    )
