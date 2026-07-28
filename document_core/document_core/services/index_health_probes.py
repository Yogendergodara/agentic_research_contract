"""Read-only index health probes (H2-M1…M4) and R5 gen-0 inventory.

Production-safe: no writes, no flag flips, no activate/sync.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Connection, Engine

from document_core.services.index_fingerprint import material_fingerprint_delta
from document_core.services.index_generation import (
    get_active_generation,
    get_generation,
)


@dataclass
class ChunkSampleRow:
    policy_ref: str
    document_id: str
    chunk_id: str
    chunk_version: int | None
    embedding_dim: int | None
    has_embedding: bool
    mismatch_chunk_version: bool
    mismatch_embed_dim: bool


@dataclass
class H2M1Report:
    tenant_id: str
    active_generation: int | None
    prior_generation: int | None
    material_delta_keys: list[str]
    clone_source_generation: int | None
    sample_rows: list[ChunkSampleRow] = field(default_factory=list)
    sample_mismatch_count: int = 0
    verdict: str = "ok"
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            **asdict(self),
            "sample_rows": [asdict(row) for row in self.sample_rows],
        }


def _embedding_dim(value: Any) -> int | None:
    if value is None:
        return None
    # pgvector may return list/tuple, memoryview, or a string like "[0.1,...]".
    if isinstance(value, (list, tuple)):
        return len(value)
    if isinstance(value, memoryview):
        # float32 vectors are common; fall back to element count unknown → None
        return None
    if isinstance(value, (bytes, bytearray)):
        return None
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        if text.startswith("[") and text.endswith("]"):
            # Approximate dim from comma count for "[a,b,c]" forms.
            inner = text[1:-1].strip()
            if not inner:
                return 0
            return inner.count(",") + 1
        return None
    try:
        # Avoid treating long stringified vectors as sequences of chars.
        if hasattr(value, "to_list"):
            return len(value.to_list())  # type: ignore[no-any-return]
        if hasattr(value, "tolist"):
            return len(value.tolist())  # type: ignore[no-any-return]
    except Exception:  # noqa: BLE001
        return None
    return None


def _chunk_version_from_meta(meta: Any) -> int | None:
    if not isinstance(meta, dict):
        return None
    raw = meta.get("chunk_version")
    try:
        return int(raw) if raw is not None else None
    except (TypeError, ValueError):
        return None


def find_prior_retired_generation(
    conn: Connection,
    tenant_id: str,
    *,
    active_generation: int,
) -> int | None:
    row = conn.execute(
        text(
            """
            SELECT index_generation
            FROM tenant_index_generations
            WHERE tenant_id = :tenant_id
              AND state = 'retired'
              AND index_generation < :active_generation
            ORDER BY index_generation DESC
            LIMIT 1
            """
        ),
        {"tenant_id": tenant_id, "active_generation": active_generation},
    ).first()
    return int(row[0]) if row else None


def probe_h2_m1_fingerprint_vs_chunks(
    conn: Connection,
    tenant_id: str,
    *,
    prior_generation: int | None = None,
) -> H2M1Report:
    """H2-M1: material fingerprint delta + stratified child chunk sample."""
    active = get_active_generation(conn, tenant_id)
    if active is None:
        return H2M1Report(
            tenant_id=tenant_id,
            active_generation=None,
            prior_generation=None,
            material_delta_keys=[],
            clone_source_generation=None,
            verdict="no_active_generation",
            notes=["no active generation"],
        )

    prior_gen = prior_generation
    if prior_gen is None:
        prior_gen = find_prior_retired_generation(
            conn, tenant_id, active_generation=active.index_generation
        )
    prior_fp: dict[str, Any] = {}
    if prior_gen is not None:
        prior_state = get_generation(conn, tenant_id, prior_gen)
        prior_fp = dict(prior_state.fingerprint) if prior_state else {}

    delta = material_fingerprint_delta(prior_fp, active.fingerprint)
    clone_src = active.fingerprint.get("clone_source_generation")
    try:
        clone_src_int = int(clone_src) if clone_src is not None else None
    except (TypeError, ValueError):
        clone_src_int = None

    expected_chunk_version = active.fingerprint.get("chunk_version")
    try:
        expected_cv = int(expected_chunk_version) if expected_chunk_version is not None else None
    except (TypeError, ValueError):
        expected_cv = None
    expected_dim = active.fingerprint.get("embedding_dim")
    try:
        expected_dim_i = int(expected_dim) if expected_dim is not None else None
    except (TypeError, ValueError):
        expected_dim_i = None

    # Stratified: one child chunk per policy_ref (DISTINCT ON).
    rows = conn.execute(
        text(
            """
            SELECT DISTINCT ON (COALESCE(v.policy_ref, v.document_id::text))
                COALESCE(v.policy_ref, '') AS policy_ref,
                c.document_id,
                c.chunk_id,
                c.metadata,
                c.embedding,
                CASE
                  WHEN c.embedding IS NULL THEN NULL
                  ELSE vector_dims(c.embedding)
                END AS embedding_dim
            FROM document_chunks c
            JOIN policy_document_versions v
              ON v.tenant_id = c.tenant_id
             AND v.document_id = c.document_id
             AND v.index_generation = c.index_generation
            WHERE c.tenant_id = :tenant_id
              AND c.index_generation = :index_generation
              AND c.chunk_role = 'child'
              AND v.kind = 'policy'
            ORDER BY COALESCE(v.policy_ref, v.document_id::text), c.chunk_id
            """
        ),
        {"tenant_id": tenant_id, "index_generation": active.index_generation},
    ).mappings()

    samples: list[ChunkSampleRow] = []
    mismatches = 0
    for row in rows:
        meta = row["metadata"] if isinstance(row["metadata"], dict) else {}
        cv = _chunk_version_from_meta(meta)
        dim = row.get("embedding_dim")
        if dim is not None:
            try:
                dim = int(dim)
            except (TypeError, ValueError):
                dim = _embedding_dim(row["embedding"])
        else:
            dim = _embedding_dim(row["embedding"])
        has_emb = row["embedding"] is not None
        # Missing metadata is inconclusive — do not fail the probe on absent fields.
        bad_cv = (
            expected_cv is not None
            and cv is not None
            and cv != expected_cv
        )
        bad_dim = (
            expected_dim_i is not None
            and dim is not None
            and dim != expected_dim_i
        )
        if bad_cv or bad_dim:
            mismatches += 1
        samples.append(
            ChunkSampleRow(
                policy_ref=str(row["policy_ref"] or ""),
                document_id=str(row["document_id"]),
                chunk_id=str(row["chunk_id"]),
                chunk_version=cv,
                embedding_dim=dim,
                has_embedding=has_emb,
                mismatch_chunk_version=bad_cv,
                mismatch_embed_dim=bad_dim,
            )
        )

    notes: list[str] = []
    verdict = "ok"
    if delta and clone_src_int is not None:
        verdict = "clone_material_stale_risk"
        notes.append(
            "material fingerprint changed while active gen carries clone_source_generation; "
            "prefer replace_policies=True; consider R2b window after staging confirm"
        )
    elif delta and mismatches > 0:
        verdict = "material_delta_with_chunk_mismatch"
        notes.append("material delta and sampled chunks disagree with fingerprint")
    elif delta and mismatches == 0:
        # Honest rebuild / legacy→versioned cutover: material changed, samples agree.
        verdict = "ok"
        notes.append(
            "material_delta_vs_prior_but_samples_match (honest rebuild or legacy fingerprint upgrade)"
        )
    elif mismatches > 0:
        verdict = "chunk_sample_mismatch"
        notes.append("no material delta vs prior, but chunk sample disagrees with fingerprint")

    return H2M1Report(
        tenant_id=tenant_id,
        active_generation=active.index_generation,
        prior_generation=prior_gen,
        material_delta_keys=sorted(delta.keys()),
        clone_source_generation=clone_src_int,
        sample_rows=samples,
        sample_mismatch_count=mismatches,
        verdict=verdict,
        notes=notes,
    )


def probe_h2_m4_null_child_embeddings(
    conn: Connection,
    tenant_id: str,
    *,
    index_generation: int | None = None,
) -> dict[str, Any]:
    """H2-M4: count child chunks with NULL embeddings on active (or given) gen."""
    active = get_active_generation(conn, tenant_id)
    gen = (
        int(index_generation)
        if index_generation is not None
        else (active.index_generation if active else None)
    )
    if gen is None:
        return {
            "tenant_id": tenant_id,
            "index_generation": None,
            "null_child_embeddings": None,
            "child_chunk_count": None,
            "verdict": "no_active_generation",
        }
    total = int(
        conn.execute(
            text(
                """
                SELECT COUNT(*) FROM document_chunks
                WHERE tenant_id = :tenant_id
                  AND index_generation = :index_generation
                  AND chunk_role = 'child'
                """
            ),
            {"tenant_id": tenant_id, "index_generation": gen},
        ).scalar()
        or 0
    )
    nulls = int(
        conn.execute(
            text(
                """
                SELECT COUNT(*) FROM document_chunks
                WHERE tenant_id = :tenant_id
                  AND index_generation = :index_generation
                  AND chunk_role = 'child'
                  AND embedding IS NULL
                """
            ),
            {"tenant_id": tenant_id, "index_generation": gen},
        ).scalar()
        or 0
    )
    return {
        "tenant_id": tenant_id,
        "index_generation": gen,
        "null_child_embeddings": nulls,
        "child_chunk_count": total,
        "verdict": "ok" if nulls == 0 else "null_embeddings_present",
    }


def list_gen0_active_tenants(conn: Connection) -> list[dict[str, Any]]:
    """R5 inventory: tenants whose active policy index generation is 0."""
    rows = conn.execute(
        text(
            """
            SELECT tenant_id, index_generation, fingerprint_hash, activated_at
            FROM tenant_index_generations
            WHERE state = 'active' AND index_generation = 0
            ORDER BY tenant_id
            """
        )
    ).mappings()
    return [
        {
            "tenant_id": str(row["tenant_id"]),
            "active_index_generation": int(row["index_generation"]),
            "fingerprint_hash": str(row["fingerprint_hash"] or ""),
            "activated_at": row["activated_at"].isoformat()
            if row["activated_at"] is not None
            else None,
            "migrate_checklist": [
                "staging first (never prod-first)",
                "sync replace_policies=True activate=False",
                "probe search / H2-M1 + H2-M4",
                "activate generation",
                "confirm refuse in-place on active",
                "invalidate caches / restart workers",
                "record old/new gen in ops log",
            ],
        }
        for row in rows
    ]


def summarize_review_compliance_stats(review_root: Path) -> dict[str, Any]:
    """H2-M2/M3: aggregate routing_catalog_search_cap_hit and fenced_catalog_miss."""
    root = Path(review_root)
    cap_hits = 0
    cap_truncated = 0
    fenced_miss = 0
    files_scanned = 0
    for path in sorted(root.rglob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        files_scanned += 1
        stats_candidates: list[dict[str, Any]] = []
        if isinstance(data, dict):
            if isinstance(data.get("compliance_stats"), dict):
                stats_candidates.append(data["compliance_stats"])
            # nested review dumps
            for key in ("result", "review", "state", "final_state"):
                nested = data.get(key)
                if isinstance(nested, dict) and isinstance(nested.get("compliance_stats"), dict):
                    stats_candidates.append(nested["compliance_stats"])
        for stats in stats_candidates:
            cap_hits += int(stats.get("routing_catalog_search_cap_hit") or 0)
            cap_truncated += int(
                stats.get("routing_catalog_search_cap_truncated_obligations") or 0
            )
            fenced_miss += int(stats.get("fenced_catalog_miss") or 0)
    return {
        "review_root": str(root),
        "files_scanned": files_scanned,
        "h2_m2": {
            "routing_catalog_search_cap_hit": cap_hits,
            "routing_catalog_search_cap_truncated_obligations": cap_truncated,
            "verdict": "ok" if cap_hits == 0 else "cap_hit_observed",
        },
        "h2_m3": {
            "fenced_catalog_miss": fenced_miss,
            "verdict": "ok" if fenced_miss == 0 else "fenced_miss_observed",
        },
    }


def run_tenant_probes(engine: Engine, tenant_id: str) -> dict[str, Any]:
    with engine.connect() as conn:
        m1 = probe_h2_m1_fingerprint_vs_chunks(conn, tenant_id)
        m4 = probe_h2_m4_null_child_embeddings(conn, tenant_id)
        return {"tenant_id": tenant_id, "h2_m1": m1.to_dict(), "h2_m4": m4}
