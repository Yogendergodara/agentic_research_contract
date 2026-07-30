"""Tenant index-generation registry, leases, and cutover helpers (P0-4/P0-5)."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Literal

from sqlalchemy import text
from sqlalchemy.engine import Connection, Engine

from document_core.services.index_fingerprint import (
    assert_embedding_revision_for_cutover,
    build_index_fingerprint,
    fingerprint_hash,
    material_clone_stale_block_reason,
    material_fingerprint_delta,
)
from document_core.config import get_settings

logger = logging.getLogger(__name__)

GenerationState = Literal["indexing", "ready", "active", "failed", "retired"]


DEFAULT_GC_RETENTION_SECONDS = 3600

# IDX-R2a ops counter (process-local; export via logs / future metrics).
_index_clone_stale_risk_hits: int = 0


def index_clone_stale_risk_hits() -> int:
    return _index_clone_stale_risk_hits


def reset_index_clone_stale_risk_hits() -> None:
    global _index_clone_stale_risk_hits
    _index_clone_stale_risk_hits = 0


@dataclass(frozen=True)
class IndexGenerationState:
    tenant_id: str
    index_generation: int
    state: GenerationState
    fingerprint: dict[str, Any]
    fingerprint_hash: str
    catalog_snapshot_hash: str
    activated_at: datetime | None = None
    retired_at: datetime | None = None


@dataclass(frozen=True)
class ReviewIndexLease:
    tenant_id: str
    review_id: str
    index_generation: int
    expires_at: datetime


class IndexGenerationError(RuntimeError):
    """Raised when generation cutover/lease rules are violated."""


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _row_to_state(row: Any) -> IndexGenerationState:
    fingerprint = row.fingerprint if isinstance(row.fingerprint, dict) else {}
    return IndexGenerationState(
        tenant_id=str(row.tenant_id),
        index_generation=int(row.index_generation),
        state=str(row.state),  # type: ignore[arg-type]
        fingerprint=fingerprint,
        fingerprint_hash=str(row.fingerprint_hash or ""),
        catalog_snapshot_hash=str(row.catalog_snapshot_hash or ""),
        activated_at=row.activated_at,
        retired_at=getattr(row, "retired_at", None),
    )


def ensure_legacy_active_generation(conn: Connection, tenant_id: str) -> IndexGenerationState:
    existing = get_active_generation(conn, tenant_id)
    if existing is not None:
        return existing
    fingerprint = build_index_fingerprint(index_generation=0)
    fp_hash = fingerprint_hash(fingerprint)
    conn.execute(
        text(
            """
            INSERT INTO tenant_index_generations (
                tenant_id, index_generation, state, fingerprint, fingerprint_hash, activated_at
            ) VALUES (
                :tenant_id, 0, 'active', CAST(:fingerprint AS jsonb), :fingerprint_hash, now()
            )
            ON CONFLICT (tenant_id, index_generation) DO UPDATE SET
                state = 'active',
                activated_at = COALESCE(tenant_index_generations.activated_at, now())
            """
        ),
        {
            "tenant_id": tenant_id,
            "fingerprint": __import__("json").dumps(fingerprint),
            "fingerprint_hash": fp_hash,
        },
    )
    active = get_active_generation(conn, tenant_id)
    if active is None:
        raise IndexGenerationError(f"failed to bootstrap generation for tenant={tenant_id}")
    return active


def get_active_generation(conn: Connection, tenant_id: str) -> IndexGenerationState | None:
    row = conn.execute(
        text(
            """
            SELECT * FROM tenant_index_generations
            WHERE tenant_id = :tenant_id AND state = 'active'
            LIMIT 1
            """
        ),
        {"tenant_id": tenant_id},
    ).mappings().first()
    return _row_to_state(row) if row else None


def get_generation(
    conn: Connection,
    tenant_id: str,
    index_generation: int,
) -> IndexGenerationState | None:
    row = conn.execute(
        text(
            """
            SELECT * FROM tenant_index_generations
            WHERE tenant_id = :tenant_id AND index_generation = :index_generation
            LIMIT 1
            """
        ),
        {"tenant_id": tenant_id, "index_generation": index_generation},
    ).mappings().first()
    return _row_to_state(row) if row else None


def resolve_readable_generation(
    conn: Connection,
    tenant_id: str,
    expected_index_generation: int | None,
    *,
    review_id: str | None = None,
) -> IndexGenerationState:
    if expected_index_generation is None:
        return ensure_legacy_active_generation(conn, tenant_id)
    state = get_generation(conn, tenant_id, expected_index_generation)
    if state is None:
        raise IndexGenerationError(
            f"unknown index_generation={expected_index_generation} for tenant={tenant_id}"
        )
    # Explicit generation pins may read build targets (indexing/ready) for sync
    # validation. Reviews acquire leases only against active generations, then
    # retain retired generations via lease checks below.
    if state.state not in {"active", "retired", "indexing", "ready"}:
        raise IndexGenerationError(
            f"index_generation={expected_index_generation} state={state.state} is not readable"
        )
    # Retired generations are readable only by the review that leased them.
    if state.state == "retired":
        if not review_id:
            raise IndexGenerationError(
                f"index_generation={expected_index_generation} is retired and requires review_id"
            )
        lease_count = conn.execute(
            text(
                """
                SELECT COUNT(*) FROM review_index_leases
                WHERE tenant_id = :tenant_id
                  AND index_generation = :index_generation
                  AND review_id = :review_id
                  AND expires_at > now()
                """
            ),
            {
                "tenant_id": tenant_id,
                "index_generation": expected_index_generation,
                "review_id": review_id,
            },
        ).scalar() or 0
        if lease_count <= 0:
            raise IndexGenerationError(
                f"index_generation={expected_index_generation} is retired with no active leases"
            )
    return state


def begin_indexing_generation(
    conn: Connection,
    tenant_id: str,
    *,
    fingerprint: dict[str, Any] | None = None,
    expected_document_count: int | None = None,
) -> IndexGenerationState:
    ensure_legacy_active_generation(conn, tenant_id)
    next_generation = int(
        conn.execute(
            text(
                """
                SELECT COALESCE(MAX(index_generation), -1) + 1
                FROM tenant_index_generations
                WHERE tenant_id = :tenant_id
                """
            ),
            {"tenant_id": tenant_id},
        ).scalar_one()
    )
    fp = fingerprint or build_index_fingerprint(index_generation=next_generation)
    fp = {**fp, "index_generation": next_generation}
    assert_embedding_revision_for_cutover(fp)
    fp_hash = fingerprint_hash(fp)
    conn.execute(
        text(
            """
            INSERT INTO tenant_index_generations (
                tenant_id, index_generation, state, fingerprint, fingerprint_hash,
                expected_document_count
            ) VALUES (
                :tenant_id, :index_generation, 'indexing', CAST(:fingerprint AS jsonb),
                :fingerprint_hash, :expected_document_count
            )
            """
        ),
        {
            "tenant_id": tenant_id,
            "index_generation": next_generation,
            "fingerprint": json.dumps(fp),
            "fingerprint_hash": fp_hash,
            "expected_document_count": expected_document_count,
        },
    )
    state = get_generation(conn, tenant_id, next_generation)
    if state is None:
        raise IndexGenerationError("failed to create indexing generation")
    return state


def update_generation_fingerprint(
    conn: Connection,
    tenant_id: str,
    index_generation: int,
    fingerprint: dict[str, Any],
) -> IndexGenerationState:
    """Rewrite fingerprint JSON for an indexing generation (clone marker, etc.)."""
    fp = {**fingerprint, "index_generation": int(index_generation)}
    fp_hash = fingerprint_hash(fp)
    conn.execute(
        text(
            """
            UPDATE tenant_index_generations
            SET fingerprint = CAST(:fingerprint AS jsonb),
                fingerprint_hash = :fingerprint_hash
            WHERE tenant_id = :tenant_id
              AND index_generation = :index_generation
              AND state = 'indexing'
            """
        ),
        {
            "tenant_id": tenant_id,
            "index_generation": index_generation,
            "fingerprint": json.dumps(fp),
            "fingerprint_hash": fp_hash,
        },
    )
    state = get_generation(conn, tenant_id, index_generation)
    if state is None:
        raise IndexGenerationError("failed to update generation fingerprint")
    return state


def _generation_validation_errors(
    conn: Connection,
    tenant_id: str,
    index_generation: int,
) -> list[str]:
    generation = get_generation(conn, tenant_id, index_generation)
    if generation is None:
        return ["generation_missing"]
    expected = conn.execute(
        text(
            """
            SELECT expected_document_count
            FROM tenant_index_generations
            WHERE tenant_id = :tenant_id AND index_generation = :index_generation
            """
        ),
        {"tenant_id": tenant_id, "index_generation": index_generation},
    ).scalar()
    document_count = int(
        conn.execute(
            text(
                """
                SELECT COUNT(*) FROM policy_document_versions
                WHERE tenant_id = :tenant_id
                  AND index_generation = :index_generation
                  AND kind = 'policy'
                  AND index_status = 'indexed'
                """
            ),
            {"tenant_id": tenant_id, "index_generation": index_generation},
        ).scalar()
        or 0
    )
    errors: list[str] = []
    if document_count == 0:
        errors.append("no_indexed_policies")
    if expected is not None and document_count != int(expected):
        errors.append(f"document_count:{document_count}!={int(expected)}")
    missing_parents = int(
        conn.execute(
            text(
                """
                SELECT COUNT(*)
                FROM policy_document_versions pdv
                WHERE pdv.tenant_id = :tenant_id
                  AND pdv.index_generation = :index_generation
                  AND pdv.kind = 'policy'
                  AND pdv.index_status = 'indexed'
                  AND NOT EXISTS (
                    SELECT 1 FROM document_chunks dc
                    WHERE dc.tenant_id = pdv.tenant_id
                      AND dc.index_generation = pdv.index_generation
                      AND dc.document_id = pdv.document_id
                      AND dc.chunk_role = 'parent'
                  )
                """
            ),
            {"tenant_id": tenant_id, "index_generation": index_generation},
        ).scalar()
        or 0
    )
    if missing_parents:
        errors.append(f"missing_parent_chunks:{missing_parents}")
    return errors


def _catalog_snapshot_hash(
    conn: Connection,
    tenant_id: str,
    index_generation: int,
) -> str:
    import hashlib

    rows = conn.execute(
        text(
            """
            SELECT document_id, COALESCE(policy_ref, ''), title, content_hash
            FROM policy_document_versions
            WHERE tenant_id = :tenant_id
              AND index_generation = :index_generation
              AND kind = 'policy'
              AND index_status = 'indexed'
            ORDER BY document_id
            """
        ),
        {"tenant_id": tenant_id, "index_generation": index_generation},
    )
    payload = "|".join(":".join(str(value) for value in row) for row in rows)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def mark_generation_ready(conn: Connection, tenant_id: str, index_generation: int) -> IndexGenerationState:
    errors = _generation_validation_errors(conn, tenant_id, index_generation)
    if errors:
        message = ";".join(errors)
        conn.execute(
            text(
                """
                UPDATE tenant_index_generations
                SET state = 'failed', build_error = :build_error
                WHERE tenant_id = :tenant_id
                  AND index_generation = :index_generation
                  AND state = 'indexing'
                """
            ),
            {
                "tenant_id": tenant_id,
                "index_generation": index_generation,
                "build_error": message,
            },
        )
        raise IndexGenerationError(
            f"generation validation failed tenant={tenant_id} "
            f"generation={index_generation}: {message}"
        )
    catalog_hash = _catalog_snapshot_hash(conn, tenant_id, index_generation)
    conn.execute(
        text(
            """
            UPDATE tenant_index_generations
            SET state = 'ready',
                catalog_snapshot_hash = :catalog_snapshot_hash,
                build_error = NULL
            WHERE tenant_id = :tenant_id
              AND index_generation = :index_generation
              AND state = 'indexing'
            """
        ),
        {
            "tenant_id": tenant_id,
            "index_generation": index_generation,
            "catalog_snapshot_hash": catalog_hash,
        },
    )
    state = get_generation(conn, tenant_id, index_generation)
    if state is None or state.state != "ready":
        raise IndexGenerationError(
            f"cannot mark generation ready tenant={tenant_id} generation={index_generation}"
        )
    return state


def mark_generation_failed(conn: Connection, tenant_id: str, index_generation: int) -> None:
    conn.execute(
        text(
            """
            UPDATE tenant_index_generations
            SET state = 'failed'
            WHERE tenant_id = :tenant_id
              AND index_generation = :index_generation
              AND state IN ('indexing', 'ready')
            """
        ),
        {"tenant_id": tenant_id, "index_generation": index_generation},
    )


def activate_generation(conn: Connection, tenant_id: str, index_generation: int) -> IndexGenerationState:
    """Atomically flip active pointer; previous active becomes retired."""
    global _index_clone_stale_risk_hits
    conn.execute(
        text(
            """
            SELECT pg_advisory_xact_lock(hashtext(:tenant_id))
            """
        ),
        {"tenant_id": tenant_id},
    )
    target = get_generation(conn, tenant_id, index_generation)
    if target is None or target.state != "ready":
        raise IndexGenerationError(
            f"generation {index_generation} must be ready before activation"
        )
    prior = get_active_generation(conn, tenant_id)
    # IDX-R2a: clone-stale risk only when material delta AND generation was cloned.
    # Honest replace_policies rebuilds change material fields without clone marker — info only.
    if prior is not None and prior.index_generation != index_generation:
        delta = material_fingerprint_delta(prior.fingerprint, target.fingerprint)
        clone_src = target.fingerprint.get("clone_source_generation")
        if delta and clone_src is not None:
            _index_clone_stale_risk_hits += 1
            logger.warning(
                "index_clone_stale_risk tenant_id=%s from_gen=%s to_gen=%s "
                "clone_source=%s material_delta=%s — use replace_policies=True / full rebuild "
                "(see INDEX_CUTOVER_RUNBOOK.md)",
                tenant_id,
                prior.index_generation,
                index_generation,
                clone_src,
                sorted(delta.keys()),
            )
        elif delta:
            logger.info(
                "index_material_fingerprint_changed tenant_id=%s from_gen=%s to_gen=%s "
                "material_delta=%s clone=false (honest rebuild path)",
                tenant_id,
                prior.index_generation,
                index_generation,
                sorted(delta.keys()),
            )
        # IDX-R2b: optional hard block when material changed under a cloned generation.
        settings = get_settings()
        block_reason = material_clone_stale_block_reason(
            prior.fingerprint,
            target.fingerprint,
            block_enabled=bool(settings.index_activate_block_material_clone_stale),
        )
        if block_reason:
            raise IndexGenerationError(block_reason)
    conn.execute(
        text(
            """
            UPDATE tenant_index_generations
            SET state = 'retired', retired_at = now()
            WHERE tenant_id = :tenant_id AND state = 'active'
            """
        ),
        {"tenant_id": tenant_id},
    )
    conn.execute(
        text(
            """
            UPDATE tenant_index_generations
            SET state = 'active', activated_at = now(), retired_at = NULL
            WHERE tenant_id = :tenant_id AND index_generation = :index_generation
            """
        ),
        {"tenant_id": tenant_id, "index_generation": index_generation},
    )
    active = get_active_generation(conn, tenant_id)
    if active is None or active.index_generation != index_generation:
        raise IndexGenerationError("activation failed")
    return active


def rollback_generation(
    conn: Connection,
    tenant_id: str,
    index_generation: int,
) -> IndexGenerationState:
    """Atomically reactivate a retained generation after a bad cutover."""
    conn.execute(
        text("SELECT pg_advisory_xact_lock(hashtext(:tenant_id))"),
        {"tenant_id": tenant_id},
    )
    target = get_generation(conn, tenant_id, index_generation)
    if target is None or target.state != "retired":
        raise IndexGenerationError(
            f"rollback target {index_generation} must be retained and retired"
        )
    conn.execute(
        text(
            """
            UPDATE tenant_index_generations
            SET state = 'retired', retired_at = now()
            WHERE tenant_id = :tenant_id AND state = 'active'
            """
        ),
        {"tenant_id": tenant_id},
    )
    conn.execute(
        text(
            """
            UPDATE tenant_index_generations
            SET state = 'active', activated_at = now(), retired_at = NULL
            WHERE tenant_id = :tenant_id AND index_generation = :index_generation
            """
        ),
        {"tenant_id": tenant_id, "index_generation": index_generation},
    )
    active = get_active_generation(conn, tenant_id)
    if active is None or active.index_generation != index_generation:
        raise IndexGenerationError("rollback activation failed")
    return active


def clone_generation_data(
    conn: Connection,
    *,
    tenant_id: str,
    source_generation: int,
    target_generation: int,
) -> None:
    """Clone an active policy snapshot into an indexing generation."""
    target = get_generation(conn, tenant_id, target_generation)
    if target is None or target.state != "indexing":
        raise IndexGenerationError("target generation must be indexing")
    conn.execute(
        text(
            """
            INSERT INTO policy_document_versions (
                tenant_id, index_generation, document_id, kind, title, policy_type,
                applies_to_contract_types, policy_ref, content_hash, source, metadata,
                index_status, indexed_at, last_verified_at
            )
            SELECT pdv.tenant_id, :target_generation, pdv.document_id, pdv.kind, pdv.title, pdv.policy_type,
                   pdv.applies_to_contract_types, pdv.policy_ref, pdv.content_hash, pdv.source, pdv.metadata,
                   pdv.index_status, pdv.indexed_at, pdv.last_verified_at
            FROM policy_document_versions pdv
            WHERE pdv.tenant_id = :tenant_id AND pdv.index_generation = :source_generation
              AND (
                pdv.index_status != 'indexed'
                OR EXISTS (
                    SELECT 1 FROM document_chunks dc
                    WHERE dc.tenant_id = pdv.tenant_id
                      AND dc.index_generation = pdv.index_generation
                      AND dc.document_id = pdv.document_id
                      AND dc.chunk_role = 'parent'
                )
              )
            ON CONFLICT (tenant_id, index_generation, document_id) DO NOTHING
            """
        ),
        {
            "tenant_id": tenant_id,
            "source_generation": source_generation,
            "target_generation": target_generation,
        },
    )
    conn.execute(
        text(
            """
            INSERT INTO document_canonical (
                tenant_id, document_id, canonical_text, index_generation
            )
            SELECT tenant_id, document_id, canonical_text, :target_generation
            FROM document_canonical
            WHERE tenant_id = :tenant_id AND index_generation = :source_generation
            ON CONFLICT (tenant_id, document_id, index_generation) DO NOTHING
            """
        ),
        {
            "tenant_id": tenant_id,
            "source_generation": source_generation,
            "target_generation": target_generation,
        },
    )
    conn.execute(
        text(
            """
            INSERT INTO document_chunks (
                tenant_id, document_id, chunk_id, chunk_role, parent_id, section_id,
                section_path, title, text, context_text, kind, policy_type,
                applies_to_contract_types, embedding, tsv, metadata, index_generation
            )
            SELECT tenant_id, document_id, chunk_id, chunk_role, parent_id, section_id,
                   section_path, title, text, context_text, kind, policy_type,
                   applies_to_contract_types, embedding, tsv, metadata, :target_generation
            FROM document_chunks
            WHERE tenant_id = :tenant_id AND index_generation = :source_generation
            ON CONFLICT (tenant_id, document_id, chunk_id, index_generation) DO NOTHING
            """
        ),
        {
            "tenant_id": tenant_id,
            "source_generation": source_generation,
            "target_generation": target_generation,
        },
    )
    conn.execute(
        text(
            """
            INSERT INTO policy_catalog_vectors (
                tenant_id, document_id, policy_ref, profile_text, embedding,
                catalog_version, updated_at, index_generation
            )
            SELECT tenant_id, document_id, policy_ref, profile_text, embedding,
                   catalog_version, updated_at, :target_generation
            FROM policy_catalog_vectors
            WHERE tenant_id = :tenant_id AND index_generation = :source_generation
            ON CONFLICT (tenant_id, document_id, index_generation) DO NOTHING
            """
        ),
        {
            "tenant_id": tenant_id,
            "source_generation": source_generation,
            "target_generation": target_generation,
        },
    )
    # IDX-R2b marker: cloned generations must not activate over material fingerprint lies.
    marked = {**target.fingerprint, "clone_source_generation": int(source_generation)}
    update_generation_fingerprint(conn, tenant_id, target_generation, marked)


def acquire_review_lease(
    conn: Connection,
    *,
    tenant_id: str,
    review_id: str,
    ttl_seconds: int = 3600,
    index_generation: int | None = None,
) -> ReviewIndexLease:
    active = (
        resolve_readable_generation(conn, tenant_id, index_generation)
        if index_generation is not None
        else ensure_legacy_active_generation(conn, tenant_id)
    )
    expires_at = _utcnow() + timedelta(seconds=max(30, ttl_seconds))
    conn.execute(
        text(
            """
            INSERT INTO review_index_leases (
                tenant_id, review_id, index_generation, expires_at, last_heartbeat_at
            ) VALUES (
                :tenant_id, :review_id, :index_generation, :expires_at, now()
            )
            ON CONFLICT (tenant_id, review_id) DO UPDATE SET
                index_generation = EXCLUDED.index_generation,
                expires_at = EXCLUDED.expires_at,
                last_heartbeat_at = now()
            """
        ),
        {
            "tenant_id": tenant_id,
            "review_id": review_id,
            "index_generation": active.index_generation,
            "expires_at": expires_at,
        },
    )
    return ReviewIndexLease(
        tenant_id=tenant_id,
        review_id=review_id,
        index_generation=active.index_generation,
        expires_at=expires_at,
    )


def heartbeat_review_lease(
    conn: Connection,
    *,
    tenant_id: str,
    review_id: str,
    ttl_seconds: int = 3600,
) -> ReviewIndexLease:
    expires_at = _utcnow() + timedelta(seconds=max(30, ttl_seconds))
    row = conn.execute(
        text(
            """
            UPDATE review_index_leases
            SET expires_at = :expires_at, last_heartbeat_at = now()
            WHERE tenant_id = :tenant_id AND review_id = :review_id
            RETURNING *
            """
        ),
        {
            "tenant_id": tenant_id,
            "review_id": review_id,
            "expires_at": expires_at,
        },
    ).mappings().first()
    if row is None:
        raise IndexGenerationError(f"lease not found for review_id={review_id}")
    return ReviewIndexLease(
        tenant_id=str(row.tenant_id),
        review_id=str(row.review_id),
        index_generation=int(row.index_generation),
        expires_at=row.expires_at,
    )


def release_review_lease(conn: Connection, *, tenant_id: str, review_id: str) -> None:
    conn.execute(
        text(
            """
            DELETE FROM review_index_leases
            WHERE tenant_id = :tenant_id AND review_id = :review_id
            """
        ),
        {"tenant_id": tenant_id, "review_id": review_id},
    )


def generation_has_active_leases(
    conn: Connection,
    tenant_id: str,
    index_generation: int,
) -> bool:
    count = conn.execute(
        text(
            """
            SELECT COUNT(*) FROM review_index_leases
            WHERE tenant_id = :tenant_id
              AND index_generation = :index_generation
              AND expires_at > now()
            """
        ),
        {"tenant_id": tenant_id, "index_generation": index_generation},
    ).scalar() or 0
    return int(count) > 0


def garbage_collect_generation(
    conn: Connection,
    tenant_id: str,
    index_generation: int,
    *,
    min_retention_seconds: int = DEFAULT_GC_RETENTION_SECONDS,
) -> None:
    state = get_generation(conn, tenant_id, index_generation)
    if state is None:
        return
    if state.state == "active":
        raise IndexGenerationError("refusing to GC active generation")
    if state.state == "indexing":
        raise IndexGenerationError("refusing to GC indexing generation")
    if generation_has_active_leases(conn, tenant_id, index_generation):
        raise IndexGenerationError("refusing to GC generation with active leases")
    if state.state == "retired":
        retired_at = state.retired_at
        if retired_at is None:
            raise IndexGenerationError("refusing to GC retired generation without retired_at")
        if retired_at.tzinfo is None:
            retired_at = retired_at.replace(tzinfo=timezone.utc)
        age_seconds = (_utcnow() - retired_at).total_seconds()
        if age_seconds < max(0, int(min_retention_seconds)):
            raise IndexGenerationError(
                f"refusing to GC generation inside retention window "
                f"age_s={int(age_seconds)} retention_s={int(min_retention_seconds)}"
            )
    conn.execute(
        text(
            """
            DELETE FROM document_chunks
            WHERE tenant_id = :tenant_id AND index_generation = :index_generation
            """
        ),
        {"tenant_id": tenant_id, "index_generation": index_generation},
    )
    conn.execute(
        text(
            """
            DELETE FROM document_canonical
            WHERE tenant_id = :tenant_id AND index_generation = :index_generation
            """
        ),
        {"tenant_id": tenant_id, "index_generation": index_generation},
    )
    conn.execute(
        text(
            """
            DELETE FROM policy_catalog_vectors
            WHERE tenant_id = :tenant_id AND index_generation = :index_generation
            """
        ),
        {"tenant_id": tenant_id, "index_generation": index_generation},
    )
    conn.execute(
        text(
            """
            DELETE FROM policy_document_versions
            WHERE tenant_id = :tenant_id AND index_generation = :index_generation
            """
        ),
        {"tenant_id": tenant_id, "index_generation": index_generation},
    )
    conn.execute(
        text(
            """
            DELETE FROM tenant_index_generations
            WHERE tenant_id = :tenant_id AND index_generation = :index_generation
            """
        ),
        {"tenant_id": tenant_id, "index_generation": index_generation},
    )
