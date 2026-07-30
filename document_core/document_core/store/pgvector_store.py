"""PostgreSQL + pgvector document store (production)."""

from __future__ import annotations

import json
import logging
import math
import time
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

from document_core.config import get_settings
from document_core.embeddings.service import embed_documents, embed_query, embeddings_available
from document_core.indexer.parent_child import CHUNK_VERSION
from document_core.services.index_generation import (
    IndexGenerationError,
    ensure_legacy_active_generation,
    get_generation,
    resolve_readable_generation,
)
from document_core.store.content_hash import (
    content_hash as compute_content_hash,
    enrich_content_hash_metadata,
)
from document_core.schemas.chunk import (
    ChunkRole,
    DocumentKind,
    DocumentTree,
    IndexedChunk,
    SearchRequest,
)
from document_core.schemas.policy_catalog import CatalogSearchHit, CatalogSearchRequest
from document_core.schemas.registry import PolicyRegistryRecord
from document_core.search.lexical import score_query

logger = logging.getLogger(__name__)


def _log_search_timing(
    *,
    tool: str,
    embed_ms: float,
    sql_ms: float,
    hits: int,
) -> None:
    """C2 — opt-in search latency split (MCP_SEARCH_TIMING_ENABLED). No-op when off."""
    if not get_settings().mcp_search_timing_enabled:
        return
    logger.info(
        "mcp_search_timing tool=%s embed_ms=%.1f sql_ms=%.1f hits=%s",
        tool,
        embed_ms,
        sql_ms,
        hits,
    )


def _document_categories(parents: list[IndexedChunk]) -> list[str]:
    from document_core.schemas.taxonomy import normalize_categories

    raw: list[str] = []
    for parent in parents:
        cats = (parent.metadata or {}).get("categories")
        if isinstance(cats, list):
            raw.extend(str(c) for c in cats)
    return normalize_categories(raw) or ["general"]


def _record_from_row(row: Any) -> PolicyRegistryRecord:
    meta = row.metadata if isinstance(row.metadata, dict) else {}
    return PolicyRegistryRecord(
        tenant_id=row.tenant_id,
        document_id=row.document_id,
        policy_ref=row.policy_ref or "",
        title=row.title,
        kind=row.kind,
        policy_type=row.policy_type,
        index_status=row.index_status,
        content_hash=row.content_hash,
        source=row.source or "upload",
        metadata=meta,
        indexed_at=row.indexed_at,
    )


def _chunk_from_row(row: Any) -> IndexedChunk:
    meta = row.metadata if isinstance(row.metadata, dict) else {}
    return IndexedChunk(
        chunk_id=row.chunk_id,
        document_id=row.document_id,
        tenant_id=row.tenant_id,
        kind=DocumentKind(row.kind),
        chunk_role=ChunkRole(row.chunk_role),
        parent_id=row.parent_id,
        section_id=row.section_id,
        section_path=row.section_path or row.section_id,
        title=row.title or row.section_id,
        text=row.text,
        context_text=row.context_text or row.text,
        policy_type=row.policy_type,
        metadata=meta,
    )


class PgVectorDocumentStore:
    """Persistent tenant-scoped document store with optional vector embeddings."""

    def __init__(self, database_url: str, *, hybrid_alpha: float = 0.5) -> None:
        self._engine: Engine = create_engine(
            database_url,
            pool_pre_ping=True,
            future=True,
            pool_size=10,
            max_overflow=20,
            pool_recycle=300,
        )
        self._hybrid_alpha = hybrid_alpha

    @property
    def engine(self) -> Engine:
        return self._engine

    def ping(self) -> bool:
        with self._engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return True

    def save_document(
        self,
        *,
        tree: DocumentTree,
        parents: list[IndexedChunk],
        children: list[IndexedChunk],
    ) -> None:
        tenant_id = (
            parents[0].tenant_id
            if parents
            else children[0].tenant_id
        )
        document_id = tree.document_id
        kind = parents[0].kind if parents else children[0].kind
        title = tree.title
        policy_type = parents[0].policy_type if parents else children[0].policy_type
        base_meta = dict(parents[0].metadata if parents else (children[0].metadata if children else {}))
        metadata = {
            **base_meta,
            "categories": _document_categories(parents),
            "chunk_version": int(base_meta.get("chunk_version") or CHUNK_VERSION),
        }
        if base_meta.get("subject_prefix_version") is not None:
            metadata["subject_prefix_version"] = int(base_meta["subject_prefix_version"])
        # IDX-R3/R4: enrich only when flags ON (default OFF — no hash change).
        settings = get_settings()
        metadata = enrich_content_hash_metadata(
            metadata,
            settings=settings,
            parents=parents,
        )
        # Persist enriched identity fields onto parent metadata for probes / skip path.
        for parent in parents:
            parent.metadata = {**(parent.metadata or {}), **{
                k: metadata[k]
                for k in (
                    "content_hash_schema_version",
                    "chunk_config_hash",
                    "embedding_identity_hash",
                    "section_categories_digest",
                )
                if k in metadata
            }}
        policy_ref = metadata.get("policy_ref")
        hash_meta = {
            "categories": metadata.get("categories") if metadata else None,
            "policy_type": policy_type,
            "chunk_version": metadata.get("chunk_version"),
        }
        if metadata.get("subject_prefix_version") is not None:
            hash_meta["subject_prefix_version"] = metadata.get("subject_prefix_version")
        for key in (
            "content_hash_schema_version",
            "chunk_config_hash",
            "embedding_identity_hash",
            "section_categories_digest",
        ):
            if metadata.get(key) is not None:
                hash_meta[key] = metadata.get(key)
        content_hash = compute_content_hash(
            tree.canonical_text,
            hash_meta,
            settings=settings,
        )

        child_texts = [c.context_text or c.text for c in children]

        with self._engine.begin() as conn:
            active = ensure_legacy_active_generation(conn, tenant_id)
            target_generation = int(
                metadata.get("index_generation")
                if metadata.get("index_generation") is not None
                else active.index_generation
            )
            target_state = get_generation(conn, tenant_id, target_generation)
            if target_state is None:
                raise ValueError(
                    f"unknown target index_generation={target_generation} for tenant={tenant_id}"
                )
            if target_generation != active.index_generation and target_state.state != "indexing":
                raise ValueError(
                    f"target index_generation={target_generation} must be indexing"
                )
            if (
                kind == DocumentKind.POLICY
                and active.index_generation > 0
                and target_generation == active.index_generation
            ):
                raise ValueError(
                    "refusing in-place policy write to active generation; "
                    "begin a new indexing generation"
                )
            existing_hash = conn.execute(
                text(
                    """
                    SELECT content_hash FROM policy_document_versions
                    WHERE tenant_id = :tenant_id
                      AND index_generation = :index_generation
                      AND document_id = :document_id
                    """
                ),
                {
                    "tenant_id": tenant_id,
                    "index_generation": target_generation,
                    "document_id": document_id,
                },
            ).scalar()
            chunk_count = 0
            if existing_hash == content_hash:
                chunk_count = conn.execute(
                    text(
                        """
                        SELECT COUNT(*) FROM document_chunks
                        WHERE tenant_id = :tenant_id
                          AND document_id = :document_id
                          AND index_generation = :index_generation
                        """
                    ),
                    {
                        "tenant_id": tenant_id,
                        "document_id": document_id,
                        "index_generation": target_generation,
                    },
                ).scalar() or 0

            if existing_hash == content_hash and chunk_count > 0:
                if kind == DocumentKind.POLICY and metadata.get("catalog_profile"):
                    merged = json.dumps(metadata or {})
                    conn.execute(
                        text(
                            """
                            UPDATE policy_documents
                            SET metadata = metadata || CAST(:metadata AS jsonb),
                                index_status = 'indexed',
                                indexed_at = now(),
                                last_verified_at = now()
                            WHERE tenant_id = :tenant_id AND document_id = :document_id
                            """
                        ),
                        {
                            "tenant_id": tenant_id,
                            "document_id": document_id,
                            "metadata": merged,
                        },
                    )
                    self._upsert_policy_catalog_vector(
                        conn,
                        tenant_id=tenant_id,
                        document_id=document_id,
                        policy_ref=str(policy_ref or ""),
                        title=title,
                        metadata=metadata,
                        index_generation=target_generation,
                    )
                else:
                    conn.execute(
                        text(
                            """
                            UPDATE policy_documents
                            SET index_status = 'indexed', indexed_at = now(), last_verified_at = now()
                            WHERE tenant_id = :tenant_id AND document_id = :document_id
                            """
                        ),
                        {"tenant_id": tenant_id, "document_id": document_id},
                    )
                logger.debug(
                    "skip re-index unchanged document tenant=%s document_id=%s generation=%s",
                    tenant_id,
                    document_id,
                    target_generation,
                )
                return

            # Embed only after skip checks fail, and before any destructive write.
            existing_chunk_count = int(
                conn.execute(
                    text(
                        """
                        SELECT COUNT(*) FROM document_chunks
                        WHERE tenant_id = :tenant_id
                          AND document_id = :document_id
                          AND index_generation = :index_generation
                        """
                    ),
                    {
                        "tenant_id": tenant_id,
                        "document_id": document_id,
                        "index_generation": target_generation,
                    },
                ).scalar()
                or 0
            )
            embeddings = embed_documents(child_texts) if children else []
            if (
                children
                and embeddings_available()
                and embeddings is None
                and existing_chunk_count > 0
            ):
                raise RuntimeError(
                    "embedding service returned None; refusing destructive reindex "
                    f"for tenant={tenant_id} document_id={document_id}"
                )
            if embeddings is not None and len(embeddings) != len(children):
                raise RuntimeError(
                    f"embedding count mismatch expected={len(children)} actual={len(embeddings)}"
                )
            if embeddings is not None:
                expected_dim = int(get_settings().embedding_dim)
                wrong_dims = [
                    len(vector)
                    for vector in embeddings
                    if len(vector) != expected_dim
                ]
                if wrong_dims:
                    raise RuntimeError(
                        f"embedding dimension mismatch expected={expected_dim} actual={wrong_dims[0]}"
                    )

            # Replace only the target generation. Prior generations remain readable
            # for leased reviews until garbage collection.
            conn.execute(
                text(
                    """
                    DELETE FROM document_chunks
                    WHERE tenant_id = :tenant_id
                      AND document_id = :document_id
                      AND index_generation = :index_generation
                    """
                ),
                {
                    "tenant_id": tenant_id,
                    "document_id": document_id,
                    "index_generation": target_generation,
                },
            )
            conn.execute(
                text(
                    """
                    INSERT INTO policy_document_versions (
                        tenant_id, index_generation, document_id, kind, title,
                        policy_type, applies_to_contract_types, policy_ref,
                        content_hash, source, metadata, index_status,
                        indexed_at, last_verified_at
                    ) VALUES (
                        :tenant_id, :index_generation, :document_id, :kind, :title,
                        :policy_type, :applies_to, :policy_ref,
                        :content_hash, :source, CAST(:metadata AS jsonb), 'indexed',
                        now(), now()
                    )
                    ON CONFLICT (tenant_id, index_generation, document_id) DO UPDATE SET
                        kind = EXCLUDED.kind,
                        title = EXCLUDED.title,
                        policy_type = EXCLUDED.policy_type,
                        applies_to_contract_types = EXCLUDED.applies_to_contract_types,
                        policy_ref = EXCLUDED.policy_ref,
                        content_hash = EXCLUDED.content_hash,
                        source = EXCLUDED.source,
                        metadata = EXCLUDED.metadata,
                        index_status = 'indexed',
                        indexed_at = now(),
                        last_verified_at = now()
                    """
                ),
                {
                    "tenant_id": tenant_id,
                    "index_generation": target_generation,
                    "document_id": document_id,
                    "kind": kind.value,
                    "title": title,
                    "policy_type": policy_type,
                    "applies_to": [],
                    "policy_ref": policy_ref,
                    "content_hash": content_hash,
                    "source": metadata.get("source", "upload") if metadata else "upload",
                    "metadata": json.dumps(metadata or {}),
                },
            )
            conn.execute(
                text(
                    """
                    INSERT INTO policy_documents (
                        tenant_id, document_id, kind, title, policy_type,
                        applies_to_contract_types, policy_ref, content_hash,
                        source, metadata, index_status, last_verified_at
                    ) VALUES (
                        :tenant_id, :document_id, :kind, :title, :policy_type,
                        :applies_to, :policy_ref, :content_hash,
                        :source, CAST(:metadata AS jsonb), 'indexed', now()
                    )
                    ON CONFLICT (tenant_id, document_id) DO UPDATE SET
                        kind = EXCLUDED.kind,
                        title = EXCLUDED.title,
                        policy_type = EXCLUDED.policy_type,
                        applies_to_contract_types = EXCLUDED.applies_to_contract_types,
                        policy_ref = EXCLUDED.policy_ref,
                        content_hash = EXCLUDED.content_hash,
                        source = EXCLUDED.source,
                        metadata = EXCLUDED.metadata,
                        index_status = 'indexed',
                        indexed_at = now(),
                        last_verified_at = now()
                    """
                ),
                {
                    "tenant_id": tenant_id,
                    "document_id": document_id,
                    "kind": kind.value,
                    "title": title,
                    "policy_type": policy_type,
                    "applies_to": [],
                    "policy_ref": policy_ref,
                    "content_hash": content_hash,
                    "source": metadata.get("source", "upload") if metadata else "upload",
                    "metadata": json.dumps(metadata or {}),
                },
            )
            conn.execute(
                text(
                    """
                    INSERT INTO document_canonical (
                        tenant_id, document_id, index_generation, canonical_text
                    )
                    VALUES (
                        :tenant_id, :document_id, :index_generation, :canonical_text
                    )
                    ON CONFLICT (tenant_id, document_id, index_generation) DO UPDATE SET
                        canonical_text = EXCLUDED.canonical_text
                    """
                ),
                {
                    "tenant_id": tenant_id,
                    "document_id": document_id,
                    "index_generation": target_generation,
                    "canonical_text": tree.canonical_text,
                },
            )

            all_chunks = parents + children
            child_index = 0
            for chunk in all_chunks:
                embedding_literal: str | None = None
                if chunk.chunk_role == ChunkRole.CHILD and embeddings is not None:
                    if child_index < len(embeddings):
                        embedding_literal = _vector_literal(embeddings[child_index])
                        child_index += 1

                conn.execute(
                    text(
                        """
                        INSERT INTO document_chunks (
                            tenant_id, document_id, chunk_id, chunk_role, parent_id,
                            section_id, section_path, title, text, context_text,
                            kind, policy_type, applies_to_contract_types,
                            embedding, tsv, metadata, index_generation
                        ) VALUES (
                            :tenant_id, :document_id, :chunk_id, :chunk_role, :parent_id,
                            :section_id, :section_path, :title, :text, :context_text,
                            :kind, :policy_type, :applies_to,
                            CASE WHEN :embedding IS NULL THEN NULL ELSE CAST(:embedding AS vector) END,
                            to_tsvector('english', COALESCE(:context_text, :text)),
                            CAST(:metadata AS jsonb),
                            :index_generation
                        )
                        ON CONFLICT (tenant_id, document_id, chunk_id, index_generation) DO UPDATE SET
                            chunk_role = EXCLUDED.chunk_role,
                            parent_id = EXCLUDED.parent_id,
                            section_id = EXCLUDED.section_id,
                            section_path = EXCLUDED.section_path,
                            title = EXCLUDED.title,
                            text = EXCLUDED.text,
                            context_text = EXCLUDED.context_text,
                            kind = EXCLUDED.kind,
                            policy_type = EXCLUDED.policy_type,
                            applies_to_contract_types = EXCLUDED.applies_to_contract_types,
                            embedding = EXCLUDED.embedding,
                            tsv = EXCLUDED.tsv,
                            metadata = EXCLUDED.metadata
                        """
                    ),
                    {
                        "tenant_id": chunk.tenant_id,
                        "document_id": chunk.document_id,
                        "chunk_id": chunk.chunk_id,
                        "chunk_role": chunk.chunk_role.value,
                        "parent_id": chunk.parent_id,
                        "section_id": chunk.section_id,
                        "section_path": chunk.section_path,
                        "title": chunk.title,
                        "text": chunk.text,
                        "context_text": chunk.context_text or chunk.text,
                        "kind": chunk.kind.value,
                        "policy_type": chunk.policy_type,
                        "applies_to": [],
                        "embedding": embedding_literal,
                        "metadata": json.dumps(chunk.metadata or {}),
                        "index_generation": target_generation,
                    },
                )

            if kind == DocumentKind.POLICY and metadata.get("catalog_profile"):
                self._upsert_policy_catalog_vector(
                    conn,
                    tenant_id=tenant_id,
                    document_id=document_id,
                    policy_ref=str(policy_ref or ""),
                    title=title,
                    metadata=metadata,
                    index_generation=target_generation,
                )

    def _upsert_policy_catalog_vector(
        self,
        conn,
        *,
        tenant_id: str,
        document_id: UUID,
        policy_ref: str,
        title: str,
        metadata: dict[str, Any],
        index_generation: int,
    ) -> None:
        raw_profile = metadata.get("catalog_profile")
        if not isinstance(raw_profile, dict):
            return
        profile_text = str(raw_profile.get("profile_text") or "").strip()
        if not profile_text:
            profile_text = ". ".join(
                p
                for p in [title, str(raw_profile.get("summary") or "")]
                if p
            ).strip()
        if not profile_text:
            return
        catalog_version = int(raw_profile.get("catalog_version") or 1)
        embedding_literal: str | None = None
        if embeddings_available():
            vectors = embed_documents([profile_text])
            if vectors is None:
                # Embedding service failed transiently — store catalog entry without
                # a vector rather than crashing the whole indexing generation.
                # Keyword-based catalog search still works; semantic catalog search
                # will resume on the next re-index when embeddings are available.
                logger.warning(
                    "catalog embedding returned None for tenant=%s document_id=%s; "
                    "storing catalog entry without embedding vector",
                    tenant_id,
                    document_id,
                )
                vectors = []
            if vectors:
                embedding_literal = _vector_literal(vectors[0])
        conn.execute(
            text(
                """
                INSERT INTO policy_catalog_vectors (
                    tenant_id, document_id, policy_ref, profile_text,
                    embedding, catalog_version, updated_at, index_generation
                ) VALUES (
                    :tenant_id, :document_id, :policy_ref, :profile_text,
                    CASE WHEN :embedding IS NULL THEN NULL ELSE CAST(:embedding AS vector) END,
                    :catalog_version, now(), :index_generation
                )
                ON CONFLICT (tenant_id, document_id, index_generation) DO UPDATE SET
                    policy_ref = EXCLUDED.policy_ref,
                    profile_text = EXCLUDED.profile_text,
                    embedding = EXCLUDED.embedding,
                    catalog_version = EXCLUDED.catalog_version,
                    updated_at = now()
                """
            ),
            {
                "tenant_id": tenant_id,
                "document_id": document_id,
                "policy_ref": policy_ref or None,
                "profile_text": profile_text,
                "embedding": embedding_literal,
                "catalog_version": catalog_version,
                "index_generation": index_generation,
            },
        )

    def _resolve_generation_for_read(
        self,
        conn,
        tenant_id: str,
        expected_index_generation: int | None,
        expected_review_id: str | None = None,
    ) -> int:
        state = resolve_readable_generation(
            conn,
            tenant_id,
            expected_index_generation,
            review_id=expected_review_id,
        )
        return int(state.index_generation)

    def search_policy_catalog(
        self,
        request: CatalogSearchRequest,
    ) -> list[CatalogSearchHit]:
        params: dict[str, Any] = {
            "tenant_id": request.tenant_id,
            "query": request.query,
            "limit": request.top_k,
        }
        doc_filter = ""
        if request.document_ids:
            params["document_ids"] = [str(doc_id) for doc_id in request.document_ids]
            doc_filter = " AND pcv.document_id = ANY(CAST(:document_ids AS uuid[]))"

        use_hybrid = embeddings_available()
        t_embed = time.perf_counter()
        query_vec = embed_query(request.query) if use_hybrid else None
        embed_ms = (time.perf_counter() - t_embed) * 1000.0 if use_hybrid else 0.0
        if query_vec and _is_valid_query_vector(query_vec):
            params["vec"] = _vector_literal(query_vec)
            params["alpha"] = self._hybrid_alpha
            sql = f"""
                SELECT pcv.document_id, pcv.policy_ref, pdv.title,
                    (:alpha * (1 - (pcv.embedding <=> CAST(:vec AS vector)))
                     + (1 - :alpha) * ts_rank(pcv.tsv, plainto_tsquery('english', :query))) AS score,
                    COALESCE(pdv.metadata->'catalog_profile'->>'summary', '') AS summary
                FROM policy_catalog_vectors pcv
                JOIN policy_document_versions pdv
                  ON pdv.tenant_id = pcv.tenant_id
                 AND pdv.index_generation = pcv.index_generation
                 AND pdv.document_id = pcv.document_id
                WHERE pcv.tenant_id = :tenant_id
                  AND pcv.index_generation = :index_generation
                  AND pdv.index_status = 'indexed'
                  AND pcv.embedding IS NOT NULL
                  {doc_filter}
                ORDER BY score DESC
                LIMIT :limit
            """
        else:
            sql = f"""
                SELECT pcv.document_id, pcv.policy_ref, pdv.title,
                    ts_rank(pcv.tsv, plainto_tsquery('english', :query)) AS score,
                    COALESCE(pdv.metadata->'catalog_profile'->>'summary', '') AS summary
                FROM policy_catalog_vectors pcv
                JOIN policy_document_versions pdv
                  ON pdv.tenant_id = pcv.tenant_id
                 AND pdv.index_generation = pcv.index_generation
                 AND pdv.document_id = pcv.document_id
                WHERE pcv.tenant_id = :tenant_id
                  AND pcv.index_generation = :index_generation
                  AND pdv.index_status = 'indexed'
                  AND pcv.tsv @@ plainto_tsquery('english', :query)
                  {doc_filter}
                ORDER BY score DESC
                LIMIT :limit
            """

        hits: list[CatalogSearchHit] = []
        t_sql = time.perf_counter()
        with self._engine.connect() as conn:
            try:
                params["index_generation"] = self._resolve_generation_for_read(
                    conn,
                    request.tenant_id,
                    request.expected_index_generation,
                    request.expected_review_id,
                )
            except IndexGenerationError as exc:
                raise ValueError(str(exc)) from exc
            rows = conn.execute(text(sql), params).mappings()
            for row in rows:
                score = float(row["score"] or 0.0)
                if not math.isfinite(score):
                    score = 0.0
                if score <= 0 and not query_vec:
                    continue
                hits.append(
                    CatalogSearchHit(
                        document_id=row["document_id"],
                        policy_ref=str(row["policy_ref"] or ""),
                        title=str(row["title"] or ""),
                        score=score,
                        summary=str(row["summary"] or ""),
                    )
                )
        _log_search_timing(
            tool="search_policy_catalog",
            embed_ms=embed_ms,
            sql_ms=(time.perf_counter() - t_sql) * 1000.0,
            hits=len(hits),
        )
        return hits

    def get_parents(
        self,
        tenant_id: str,
        document_id: UUID,
        *,
        expected_index_generation: int | None = None,
        expected_review_id: str | None = None,
    ) -> list[IndexedChunk]:
        with self._engine.connect() as conn:
            generation = self._resolve_generation_for_read(
                conn, tenant_id, expected_index_generation, expected_review_id
            )
            rows = conn.execute(
                text(
                    """
                    SELECT * FROM document_chunks
                    WHERE tenant_id = :tenant_id AND document_id = :document_id
                      AND chunk_role = 'parent'
                      AND index_generation = :index_generation
                      AND EXISTS (
                        SELECT 1 FROM policy_document_versions pdv
                        WHERE pdv.tenant_id = document_chunks.tenant_id
                          AND pdv.index_generation = document_chunks.index_generation
                          AND pdv.document_id = document_chunks.document_id
                          AND pdv.index_status = 'indexed'
                      )
                    ORDER BY section_path
                    """
                ),
                {
                    "tenant_id": tenant_id,
                    "document_id": document_id,
                    "index_generation": generation,
                },
            ).mappings()
            return [_chunk_from_row(row) for row in rows]

    def get_children(
        self,
        tenant_id: str,
        document_id: UUID,
        *,
        expected_index_generation: int | None = None,
        expected_review_id: str | None = None,
    ) -> list[IndexedChunk]:
        with self._engine.connect() as conn:
            generation = self._resolve_generation_for_read(
                conn, tenant_id, expected_index_generation, expected_review_id
            )
            rows = conn.execute(
                text(
                    """
                    SELECT * FROM document_chunks
                    WHERE tenant_id = :tenant_id AND document_id = :document_id
                      AND chunk_role = 'child'
                      AND index_generation = :index_generation
                      AND EXISTS (
                        SELECT 1 FROM policy_document_versions pdv
                        WHERE pdv.tenant_id = document_chunks.tenant_id
                          AND pdv.index_generation = document_chunks.index_generation
                          AND pdv.document_id = document_chunks.document_id
                          AND pdv.index_status = 'indexed'
                      )
                    """
                ),
                {
                    "tenant_id": tenant_id,
                    "document_id": document_id,
                    "index_generation": generation,
                },
            ).mappings()
            return [_chunk_from_row(row) for row in rows]

    def get_canonical_text(
        self,
        tenant_id: str,
        document_id: UUID,
        *,
        expected_index_generation: int | None = None,
        expected_review_id: str | None = None,
    ) -> str | None:
        with self._engine.connect() as conn:
            generation = self._resolve_generation_for_read(
                conn, tenant_id, expected_index_generation, expected_review_id
            )
            row = conn.execute(
                text(
                    """
                    SELECT canonical_text FROM document_canonical
                    WHERE tenant_id = :tenant_id
                      AND document_id = :document_id
                      AND index_generation = :index_generation
                    """
                ),
                {
                    "tenant_id": tenant_id,
                    "document_id": document_id,
                    "index_generation": generation,
                },
            ).first()
            return row[0] if row else None

    def list_documents(
        self,
        tenant_id: str,
        kind: DocumentKind | None = None,
        *,
        expected_index_generation: int | None = None,
        expected_review_id: str | None = None,
    ) -> list[UUID]:
        query = """
            SELECT document_id FROM policy_document_versions
            WHERE tenant_id = :tenant_id
              AND index_generation = :index_generation
              AND index_status = 'indexed'
        """
        params: dict[str, Any] = {"tenant_id": tenant_id}
        if kind is not None:
            query += " AND kind = :kind"
            params["kind"] = kind.value
        with self._engine.connect() as conn:
            params["index_generation"] = self._resolve_generation_for_read(
                conn,
                tenant_id,
                expected_index_generation,
                expected_review_id,
            )
            rows = conn.execute(text(query), params)
            return [row[0] for row in rows]

    def get_parent_by_section(
        self,
        tenant_id: str,
        document_id: UUID,
        section_id: str,
        *,
        expected_index_generation: int | None = None,
        expected_review_id: str | None = None,
    ) -> IndexedChunk | None:
        with self._engine.connect() as conn:
            generation = self._resolve_generation_for_read(
                conn, tenant_id, expected_index_generation, expected_review_id
            )
            row = conn.execute(
                text(
                    """
                    SELECT * FROM document_chunks
                    WHERE tenant_id = :tenant_id AND document_id = :document_id
                      AND chunk_role = 'parent' AND section_id = :section_id
                      AND index_generation = :index_generation
                      AND EXISTS (
                        SELECT 1 FROM policy_document_versions pdv
                        WHERE pdv.tenant_id = document_chunks.tenant_id
                          AND pdv.index_generation = document_chunks.index_generation
                          AND pdv.document_id = document_chunks.document_id
                          AND pdv.index_status = 'indexed'
                      )
                    LIMIT 1
                    """
                ),
                {
                    "tenant_id": tenant_id,
                    "document_id": document_id,
                    "section_id": section_id,
                    "index_generation": generation,
                },
            ).mappings().first()
            return _chunk_from_row(row) if row else None

    def upsert_policy_registry(
        self,
        *,
        tenant_id: str,
        document_id: UUID,
        policy_ref: str,
        title: str,
        kind: str,
        policy_type: str | None,
        source: str,
        metadata: dict,
        index_status: Literal["pending", "indexed", "failed"],
    ) -> PolicyRegistryRecord:
        merged_meta = dict(metadata)
        with self._engine.begin() as conn:
            conn.execute(
                text(
                    """
                    INSERT INTO policy_documents (
                        tenant_id, document_id, kind, title, policy_type,
                        applies_to_contract_types, policy_ref, content_hash,
                        source, metadata, index_status
                    ) VALUES (
                        :tenant_id, :document_id, :kind, :title, :policy_type,
                        :applies_to, :policy_ref, NULL,
                        :source, CAST(:metadata AS jsonb), :index_status
                    )
                    ON CONFLICT (tenant_id, document_id) DO UPDATE SET
                        title = EXCLUDED.title,
                        policy_type = COALESCE(EXCLUDED.policy_type, policy_documents.policy_type),
                        applies_to_contract_types = EXCLUDED.applies_to_contract_types,
                        policy_ref = EXCLUDED.policy_ref,
                        source = EXCLUDED.source,
                        metadata = policy_documents.metadata || EXCLUDED.metadata,
                        index_status = CASE
                            WHEN policy_documents.index_status = 'indexed' THEN policy_documents.index_status
                            ELSE EXCLUDED.index_status
                        END
                    """
                ),
                {
                    "tenant_id": tenant_id,
                    "document_id": document_id,
                    "kind": kind,
                    "title": title,
                    "policy_type": policy_type,
                    "applies_to": [],
                    "policy_ref": policy_ref,
                    "source": source,
                    "metadata": json.dumps(merged_meta),
                    "index_status": index_status,
                },
            )
            row = conn.execute(
                text(
                    """
                    SELECT * FROM policy_documents
                    WHERE tenant_id = :tenant_id AND document_id = :document_id
                    """
                ),
                {"tenant_id": tenant_id, "document_id": document_id},
            ).mappings().one()
        return _record_from_row(row)

    def get_policy_by_ref(
        self,
        tenant_id: str,
        policy_ref: str,
        *,
        expected_index_generation: int | None = None,
        expected_review_id: str | None = None,
    ) -> PolicyRegistryRecord | None:
        with self._engine.connect() as conn:
            generation = self._resolve_generation_for_read(
                conn, tenant_id, expected_index_generation, expected_review_id
            )
            row = conn.execute(
                text(
                    """
                    SELECT * FROM policy_document_versions
                    WHERE tenant_id = :tenant_id
                      AND index_generation = :index_generation
                      AND policy_ref = :policy_ref
                    LIMIT 1
                    """
                ),
                {
                    "tenant_id": tenant_id,
                    "index_generation": generation,
                    "policy_ref": policy_ref,
                },
            ).mappings().first()
            if row is None:
                # Registry-only rows (register before first index) live in
                # policy_documents until a generation version is written.
                row = conn.execute(
                    text(
                        """
                        SELECT * FROM policy_documents
                        WHERE tenant_id = :tenant_id AND policy_ref = :policy_ref
                        LIMIT 1
                        """
                    ),
                    {"tenant_id": tenant_id, "policy_ref": policy_ref},
                ).mappings().first()
        return _record_from_row(row) if row else None

    def get_policy_registry_by_document_id(
        self,
        tenant_id: str,
        document_id: UUID,
        *,
        expected_index_generation: int | None = None,
        expected_review_id: str | None = None,
    ) -> PolicyRegistryRecord | None:
        with self._engine.connect() as conn:
            generation = self._resolve_generation_for_read(
                conn, tenant_id, expected_index_generation, expected_review_id
            )
            row = conn.execute(
                text(
                    """
                    SELECT * FROM policy_document_versions
                    WHERE tenant_id = :tenant_id
                      AND index_generation = :index_generation
                      AND document_id = :document_id
                    LIMIT 1
                    """
                ),
                {
                    "tenant_id": tenant_id,
                    "index_generation": generation,
                    "document_id": document_id,
                },
            ).mappings().first()
        return _record_from_row(row) if row else None

    def tombstone_policy_by_ref(self, tenant_id: str, policy_ref: str) -> PolicyRegistryRecord | None:
        with self._engine.begin() as conn:
            active = ensure_legacy_active_generation(conn, tenant_id)
            row = conn.execute(
                text(
                    """
                    UPDATE policy_documents
                    SET index_status = 'deleted'
                    WHERE tenant_id = :tenant_id AND policy_ref = :policy_ref
                    RETURNING *
                    """
                ),
                {"tenant_id": tenant_id, "policy_ref": policy_ref},
            ).mappings().first()
            if row is None:
                return None
            conn.execute(
                text(
                    """
                    UPDATE policy_document_versions
                    SET index_status = 'deleted'
                    WHERE tenant_id = :tenant_id
                      AND index_generation = :index_generation
                      AND policy_ref = :policy_ref
                    """
                ),
                {
                    "tenant_id": tenant_id,
                    "index_generation": active.index_generation,
                    "policy_ref": policy_ref,
                },
            )
        return _record_from_row(row)

    def list_policy_registry(
        self,
        tenant_id: str,
        *,
        kind: str | None = None,
        index_status: str | None = None,
        expected_index_generation: int | None = None,
        expected_review_id: str | None = None,
    ) -> list[PolicyRegistryRecord]:
        version_query = """
            SELECT * FROM policy_document_versions
            WHERE tenant_id = :tenant_id AND index_generation = :index_generation
        """
        registry_query = """
            SELECT * FROM policy_documents
            WHERE tenant_id = :tenant_id
        """
        params: dict[str, Any] = {"tenant_id": tenant_id}
        if kind is not None:
            version_query += " AND kind = :kind"
            registry_query += " AND kind = :kind"
            params["kind"] = kind
        if index_status is not None:
            version_query += " AND index_status = :index_status"
            registry_query += " AND index_status = :index_status"
            params["index_status"] = index_status
        else:
            version_query += " AND index_status != 'deleted'"
            registry_query += " AND index_status != 'deleted'"
        version_query += " ORDER BY title"
        registry_query += " ORDER BY title"
        with self._engine.connect() as conn:
            params["index_generation"] = self._resolve_generation_for_read(
                conn,
                tenant_id,
                expected_index_generation,
                expected_review_id,
            )
            version_rows = list(conn.execute(text(version_query), params).mappings())
            by_document_id = {
                row["document_id"]: _record_from_row(row) for row in version_rows
            }
            # Include registry-only rows (registered but not yet versioned, or
            # tombstoned before a generation snapshot existed).
            for row in conn.execute(text(registry_query), params).mappings():
                if row["document_id"] not in by_document_id:
                    by_document_id[row["document_id"]] = _record_from_row(row)
            return sorted(by_document_id.values(), key=lambda item: item.title or "")

    def set_policy_index_status(
        self,
        tenant_id: str,
        document_id: UUID,
        status: Literal["pending", "indexed", "failed"],
        *,
        error: str | None = None,
    ) -> None:
        with self._engine.begin() as conn:
            if error:
                conn.execute(
                    text(
                        """
                        UPDATE policy_documents
                        SET index_status = :status,
                            metadata = metadata || CAST(:err AS jsonb),
                            indexed_at = CASE WHEN :status = 'indexed' THEN now() ELSE indexed_at END
                        WHERE tenant_id = :tenant_id AND document_id = :document_id
                        """
                    ),
                    {
                        "tenant_id": tenant_id,
                        "document_id": document_id,
                        "status": status,
                        "err": json.dumps({"last_error": error}),
                    },
                )
            else:
                conn.execute(
                    text(
                        """
                        UPDATE policy_documents
                        SET index_status = :status,
                            indexed_at = CASE WHEN :status = 'indexed' THEN now() ELSE indexed_at END
                        WHERE tenant_id = :tenant_id AND document_id = :document_id
                        """
                    ),
                    {
                        "tenant_id": tenant_id,
                        "document_id": document_id,
                        "status": status,
                    },
                )

    def list_document_ids_by_categories(
        self,
        tenant_id: str,
        categories: list[str],
        *,
        contract_type: str | None = None,
        kind: DocumentKind = DocumentKind.POLICY,
        expected_index_generation: int | None = None,
        expected_review_id: str | None = None,
    ) -> list[UUID]:
        if not categories:
            return []
        from document_core.config import get_settings

        settings = get_settings()
        params: dict[str, Any] = {
            "tenant_id": tenant_id,
            "kind": kind.value,
            "categories": categories,
        }
        stale_filter = ""
        if settings.policy_stale_days > 0:
            params["stale_days"] = settings.policy_stale_days
            stale_filter = (
                " AND pdv.last_verified_at > now() - make_interval(days => :stale_days)"
            )
        sql = f"""
            SELECT DISTINCT pdv.document_id
            FROM policy_document_versions pdv
            WHERE pdv.tenant_id = :tenant_id AND pdv.kind = :kind
              AND pdv.index_generation = :index_generation
              AND pdv.index_status = 'indexed'
              AND (
                EXISTS (
                  SELECT 1 FROM jsonb_array_elements_text(
                    COALESCE(pdv.metadata->'categories', '[]'::jsonb)
                  ) cat
                  WHERE cat = ANY(:categories)
                )
                OR EXISTS (
                  SELECT 1 FROM document_chunks pc
                  WHERE pc.tenant_id = pdv.tenant_id
                    AND pc.index_generation = pdv.index_generation
                    AND pc.document_id = pdv.document_id
                    AND pc.chunk_role = 'parent'
                    AND EXISTS (
                      SELECT 1 FROM jsonb_array_elements_text(
                        COALESCE(pc.metadata->'categories', '[]'::jsonb)
                      ) c
                      WHERE c = ANY(:categories)
                    )
                )
              )
              {stale_filter}
        """
        with self._engine.connect() as conn:
            params["index_generation"] = self._resolve_generation_for_read(
                conn,
                tenant_id,
                expected_index_generation,
                expected_review_id,
            )
            rows = conn.execute(text(sql), params).scalars().all()
        return list(rows)

    def search_children_fts(
        self,
        request: SearchRequest,
        document_ids: list[UUID],
    ) -> list[tuple[float, IndexedChunk]]:
        if not document_ids:
            return []
        from document_core.search.fts_query import fts_tsquery_sql, normalize_fts_query_for_mode

        settings = get_settings()
        mode = settings.fts_query_mode
        fts_query = normalize_fts_query_for_mode(
            request.query or "",
            mode,
            max_terms=settings.fts_query_max_terms,
        )
        if not fts_query.strip():
            return []
        tsquery_sql = fts_tsquery_sql(mode)
        doc_filter = ""
        params: dict[str, Any] = {
            "tenant_id": request.tenant_id,
            "query": fts_query,
            "limit": request.top_k * 5,
        }
        if request.kind:
            params["kind"] = request.kind.value
            kind_filter = " AND kind = :kind"
        else:
            kind_filter = ""
        if len(document_ids) == 1:
            doc_filter = " AND document_id = :document_id"
            params["document_id"] = document_ids[0]
        else:
            doc_filter = " AND document_id = ANY(:document_ids)"
            params["document_ids"] = document_ids
        if request.policy_type:
            params["policy_type"] = request.policy_type
            policy_filter = " AND policy_type = :policy_type"
        else:
            policy_filter = ""

        sql = f"""
            SELECT *,
                ts_rank(tsv, {tsquery_sql}) AS combined_score
            FROM document_chunks
            WHERE tenant_id = :tenant_id
              AND chunk_role = 'child'
              AND index_generation = :index_generation
              AND EXISTS (
                SELECT 1 FROM policy_document_versions pdv
                WHERE pdv.tenant_id = document_chunks.tenant_id
                  AND pdv.index_generation = document_chunks.index_generation
                  AND pdv.document_id = document_chunks.document_id
                  AND pdv.index_status = 'indexed'
              )
              AND tsv @@ {tsquery_sql}
              {kind_filter}
              {doc_filter}
              {policy_filter}
            ORDER BY combined_score DESC
            LIMIT :limit
        """
        scored: list[tuple[float, IndexedChunk]] = []
        with self._engine.connect() as conn:
            try:
                params["index_generation"] = self._resolve_generation_for_read(
                    conn,
                    request.tenant_id,
                    request.expected_index_generation,
                    request.expected_review_id,
                )
            except IndexGenerationError as exc:
                raise ValueError(str(exc)) from exc
            rows = conn.execute(text(sql), params).mappings()
            for row in rows:
                child = _chunk_from_row(row)
                scored.append((float(row["combined_score"]), child))
        return scored

    def search_children_scored(
        self,
        request: SearchRequest,
        document_ids: list[UUID],
        *,
        use_hybrid: bool,
    ) -> list[tuple[float, IndexedChunk]]:
        if not document_ids:
            return []

        embed_ms = 0.0
        if use_hybrid and embeddings_available():
            t_embed = time.perf_counter()
            query_vec = embed_query(request.query)
            embed_ms = (time.perf_counter() - t_embed) * 1000.0
            if query_vec and _is_valid_query_vector(query_vec):
                t_sql = time.perf_counter()
                scored = self._search_hybrid(request, document_ids, query_vec)
                _log_search_timing(
                    tool="search_children_scored",
                    embed_ms=embed_ms,
                    sql_ms=(time.perf_counter() - t_sql) * 1000.0,
                    hits=len(scored),
                )
                return scored

        t_sql = time.perf_counter()
        scored = self._search_lexical(request, document_ids)
        _log_search_timing(
            tool="search_children_scored",
            embed_ms=embed_ms,
            sql_ms=(time.perf_counter() - t_sql) * 1000.0,
            hits=len(scored),
        )
        return scored

    def _search_lexical(
        self,
        request: SearchRequest,
        document_ids: list[UUID],
    ) -> list[tuple[float, IndexedChunk]]:
        scored: list[tuple[float, IndexedChunk]] = []
        for document_id in document_ids:
            for child in self.get_children(
                request.tenant_id,
                document_id,
                expected_index_generation=request.expected_index_generation,
                expected_review_id=request.expected_review_id,
            ):
                if not _child_matches_filters(child, request):
                    continue
                score = score_query(request.query, child.context_text or child.text)
                if score > 0:
                    scored.append((score, child))
        scored.sort(key=lambda item: item[0], reverse=True)
        return scored[: request.top_k * 3]

    def _search_hybrid(
        self,
        request: SearchRequest,
        document_ids: list[UUID],
        query_vector: list[float],
    ) -> list[tuple[float, IndexedChunk]]:
        vec_lit = _vector_literal(query_vector)
        alpha = self._hybrid_alpha
        doc_filter = ""
        params: dict[str, Any] = {
            "tenant_id": request.tenant_id,
            "query": request.query,
            "vec": vec_lit,
            "alpha": alpha,
            "limit": request.top_k * 5,
        }
        if request.kind:
            params["kind"] = request.kind.value
            kind_filter = " AND kind = :kind"
        else:
            kind_filter = ""

        if len(document_ids) == 1:
            doc_filter = " AND document_id = :document_id"
            params["document_id"] = document_ids[0]
        else:
            doc_filter = " AND document_id = ANY(:document_ids)"
            params["document_ids"] = document_ids

        if request.policy_type:
            params["policy_type"] = request.policy_type
            policy_filter = " AND policy_type = :policy_type"
        else:
            policy_filter = ""

        sql = f"""
            SELECT *,
                (
                    :alpha * COALESCE(ts_rank(tsv, plainto_tsquery('english', :query)), 0)
                    + (1 - :alpha) * COALESCE(1 - (embedding <=> CAST(:vec AS vector)), 0)
                ) AS combined_score
            FROM document_chunks
            WHERE tenant_id = :tenant_id
              AND chunk_role = 'child'
              AND index_generation = :index_generation
              AND embedding IS NOT NULL
              AND EXISTS (
                SELECT 1 FROM policy_document_versions pdv
                WHERE pdv.tenant_id = document_chunks.tenant_id
                  AND pdv.index_generation = document_chunks.index_generation
                  AND pdv.document_id = document_chunks.document_id
                  AND pdv.index_status = 'indexed'
              )
              {kind_filter}
              {doc_filter}
              {policy_filter}
            ORDER BY combined_score DESC
            LIMIT :limit
        """
        scored: list[tuple[float, IndexedChunk]] = []
        with self._engine.connect() as conn:
            try:
                params["index_generation"] = self._resolve_generation_for_read(
                    conn,
                    request.tenant_id,
                    request.expected_index_generation,
                    request.expected_review_id,
                )
            except IndexGenerationError as exc:
                raise ValueError(str(exc)) from exc
            rows = conn.execute(text(sql), params).mappings()
            for row in rows:
                child = _chunk_from_row(row)
                score = float(row["combined_score"] or 0.0)
                if not math.isfinite(score):
                    score = 0.0
                scored.append((score, child))
        return scored


def _vector_literal(vec: list[float]) -> str:
    return "[" + ",".join(f"{v:.8f}" for v in vec) + "]"


def _is_valid_query_vector(vec: list[float] | None) -> bool:
    if not vec or not isinstance(vec, (list, tuple)):
        return False
    if not all(math.isfinite(float(v)) for v in vec):
        return False
    return sum(float(v) * float(v) for v in vec) > 1e-12


def _child_matches_filters(child: IndexedChunk, request: SearchRequest) -> bool:
    if request.kind and child.kind != request.kind:
        return False
    if request.policy_type and child.policy_type != request.policy_type:
        return False
    return True
