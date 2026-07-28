"""Ingest plain-text documents into the document store."""

from __future__ import annotations

from document_core.config import get_settings
from document_core.indexer.parent_child import CHUNK_VERSION, SUBJECT_PREFIX_VERSION, build_parent_child_chunks
from document_core.parser.structured_sections import sections_to_tree
from document_core.parser.text_parser import parse_text_to_tree
from document_core.schemas.chunk import DocumentKind, IngestRequest, IngestResult, StructureConfidence, new_document_id
from document_core.services.category_tagger import apply_keyword_tags, tag_policy_sections
from document_core.services.policy_profiler import profile_policy_tree
from document_core.store.memory_store import get_store
from document_core.store.protocol import DocumentStore


async def ingest_document(
    request: IngestRequest,
    *,
    store: DocumentStore | None = None,
) -> IngestResult:
    """Layout-aware text ingest → section tree → parent/child index."""
    doc_store = store or get_store()
    document_id = request.document_id or new_document_id()
    warnings: list[str] = []

    # Reuse the registry identity when callers register-then-ingest (or re-ingest
    # a tombstoned policy_ref) without passing document_id. This prevents
    # ix_policy_documents_ref collisions across random UUIDs.
    policy_ref = str((request.metadata or {}).get("policy_ref") or "").strip()
    if (
        request.document_id is None
        and request.kind == DocumentKind.POLICY
        and policy_ref
        and hasattr(doc_store, "get_policy_by_ref")
    ):
        existing = doc_store.get_policy_by_ref(
            request.tenant_id,
            policy_ref,
            expected_index_generation=request.target_index_generation,
        )
        if existing is not None:
            document_id = existing.document_id

    if request.sections:
        tree = sections_to_tree(
            document_id=document_id,
            title=request.title,
            sections=request.sections,
        )
        warnings.append("structured sections ingest; heuristic parser skipped")
    else:
        tree = parse_text_to_tree(
            document_id=document_id,
            title=request.title,
            text=request.text,
        )

    if tree.structure_confidence == StructureConfidence.LOW:
        warnings.append(
            f"structure_confidence=low: {len(tree.sections)} section(s) from text; "
            "headings may be incomplete"
        )

    extra_meta: dict[str, object] = {}
    if request.kind == DocumentKind.POLICY:
        settings = get_settings()
        if settings.category_tagger_enabled:
            tree, extra_meta = await tag_policy_sections(
                tree,
                document_title=request.title,
                settings=settings,
            )
        else:
            apply_keyword_tags(tree, document_title=request.title)
            from document_core.services.product_family import resolve_product_family

            extra_meta = {
                "auto_tagged": True,
                "tagger": "keyword",
                "product_family": resolve_product_family(document_title=request.title),
            }

        if settings.policy_profiler_enabled and settings.policy_profiler_mode != "off":
            profile, profiler_meta = await profile_policy_tree(
                tree,
                document_title=request.title,
                settings=settings,
            )
            extra_meta["catalog_profile"] = profile.model_dump(mode="json")
            extra_meta.update(profiler_meta)

        # B4: merge governed/fixture title_aliases into profile used by alias match.
        from document_core.services.catalog_alias_merge import (
            merge_title_aliases_into_catalog_profile,
        )

        merged_profile = merge_title_aliases_into_catalog_profile(
            extra_meta.get("catalog_profile")
            if isinstance(extra_meta.get("catalog_profile"), dict)
            else None,
            (request.metadata or {}).get("title_aliases"),
        )
        if merged_profile is not None:
            extra_meta["catalog_profile"] = merged_profile

    meta = {
        **request.metadata,
        "document_title": request.title,
        "chunk_version": CHUNK_VERSION,
        **extra_meta,
    }
    settings = get_settings()
    if request.kind == DocumentKind.POLICY and bool(
        getattr(settings, "subject_prefix_enabled", False)
    ):
        meta["subject_prefix_version"] = SUBJECT_PREFIX_VERSION
    if request.target_index_generation is not None:
        meta["index_generation"] = request.target_index_generation

    parents, children, skipped_empty = build_parent_child_chunks(
        tree=tree,
        tenant_id=request.tenant_id,
        kind=request.kind,
        policy_type=request.policy_type,
        metadata=meta,
        settings=settings if request.kind == DocumentKind.POLICY else None,
    )

    # IDX-R3/R4: stamp identity onto parent metadata before save (hash uses flags).
    if request.kind == DocumentKind.POLICY and (
        settings.content_hash_include_chunk_config
        or settings.content_hash_include_section_categories
    ):
        from document_core.store.content_hash import enrich_content_hash_metadata

        stamped = enrich_content_hash_metadata(meta, settings=settings, parents=parents)
        for key in (
            "content_hash_schema_version",
            "chunk_config_hash",
            "embedding_identity_hash",
            "section_categories_digest",
        ):
            if key in stamped:
                meta[key] = stamped[key]
        for parent in parents:
            parent.metadata = {**(parent.metadata or {}), **{
                k: stamped[k] for k in stamped if k in (
                    "content_hash_schema_version",
                    "chunk_config_hash",
                    "embedding_identity_hash",
                    "section_categories_digest",
                    "chunk_version",
                    "subject_prefix_version",
                )
            }}

    if skipped_empty:
        warnings.append(f"skipped {skipped_empty} empty section(s); no parent chunks created")

    if not parents:
        warnings.append("no parent sections extracted; entire body stored as one section")

    if hasattr(doc_store, "save_document_async"):
        await doc_store.save_document_async(tree=tree, parents=parents, children=children)
    else:
        import asyncio
        await asyncio.to_thread(doc_store.save_document, tree=tree, parents=parents, children=children)

    return IngestResult(
        document_id=document_id,
        tenant_id=request.tenant_id,
        kind=request.kind,
        title=request.title,
        parent_count=len(parents),
        child_count=len(children),
        structure_confidence=tree.structure_confidence,
        warnings=warnings,
    )
