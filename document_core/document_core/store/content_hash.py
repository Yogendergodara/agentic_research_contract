"""Metadata-aware content hashing for skip/re-index decisions (IDX-R3 / R4)."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from document_core.config import DocumentCoreSettings, get_settings
from document_core.schemas.taxonomy import normalize_categories

# Included in content_hash only when R3 and/or R4 flags are ON (forces re-ingest).
CONTENT_HASH_SCHEMA_VERSION = 2

_BASE_HASH_METADATA_KEYS = frozenset(
    {"categories", "policy_type", "chunk_version", "subject_prefix_version"}
)
_R3_HASH_METADATA_KEYS = frozenset(
    {
        "content_hash_schema_version",
        "chunk_config_hash",
        "embedding_identity_hash",
    }
)
_R4_HASH_METADATA_KEYS = frozenset({"section_categories_digest"})


def _stable_digest(value: Any) -> str:
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def section_categories_digest(section_category_pairs: list[tuple[str, list[str]]]) -> str:
    """Stable digest of per-section category assignments (IDX-R4)."""
    normalized_rows: list[list[str]] = []
    for section_id, categories in section_category_pairs:
        sid = str(section_id or "").strip()
        cats = normalize_categories(categories) or []
        normalized_rows.append([sid, *cats])
    normalized_rows.sort(key=lambda row: row[0])
    return _stable_digest(normalized_rows)


def section_categories_digest_from_parents(parents: list[Any]) -> str:
    pairs: list[tuple[str, list[str]]] = []
    for parent in parents:
        meta = getattr(parent, "metadata", None) or {}
        if not isinstance(meta, dict):
            meta = {}
        cats = meta.get("categories")
        cat_list = [str(c) for c in cats] if isinstance(cats, list) else []
        pairs.append((str(getattr(parent, "section_id", "") or ""), cat_list))
    return section_categories_digest(pairs)


def enrich_content_hash_metadata(
    metadata: dict[str, Any] | None,
    *,
    settings: DocumentCoreSettings | None = None,
    parents: list[Any] | None = None,
) -> dict[str, Any]:
    """Attach R3/R4 identity fields when flags ON; never changes hash when flags OFF."""
    cfg = settings or get_settings()
    out = dict(metadata or {})
    if cfg.content_hash_include_chunk_config or cfg.content_hash_include_section_categories:
        out["content_hash_schema_version"] = int(CONTENT_HASH_SCHEMA_VERSION)
    if cfg.content_hash_include_chunk_config:
        from document_core.services.index_fingerprint import (
            chunk_config_hash,
            embedding_identity_hash,
        )

        out["chunk_config_hash"] = chunk_config_hash(cfg)
        out["embedding_identity_hash"] = embedding_identity_hash(cfg)
    if cfg.content_hash_include_section_categories and parents is not None:
        out["section_categories_digest"] = section_categories_digest_from_parents(parents)
    return out


def _active_hash_keys(settings: DocumentCoreSettings) -> frozenset[str]:
    keys = set(_BASE_HASH_METADATA_KEYS)
    if settings.content_hash_include_chunk_config:
        keys |= _R3_HASH_METADATA_KEYS
    if settings.content_hash_include_section_categories:
        keys |= _R4_HASH_METADATA_KEYS
        keys.add("content_hash_schema_version")
    return frozenset(keys)


def metadata_fingerprint(
    metadata: dict | None,
    *,
    settings: DocumentCoreSettings | None = None,
) -> dict:
    """Stable metadata subset included in content_hash.

    With R3/R4 flags OFF, behavior matches the pre-R3 key set exactly
    (no schema version) so existing hashes remain valid.
    """
    if not metadata:
        return {}
    cfg = settings or get_settings()
    active_keys = _active_hash_keys(cfg)
    out: dict = {}
    for key in sorted(active_keys):
        val = metadata.get(key)
        if val is None:
            continue
        if key == "categories":
            normalized = normalize_categories(val if isinstance(val, list) else None)
            if normalized:
                out[key] = normalized
        elif key == "policy_type":
            policy_type = str(val).strip().lower()
            if policy_type:
                out[key] = policy_type
        elif key in {"chunk_version", "subject_prefix_version", "content_hash_schema_version"}:
            try:
                out[key] = int(val)
            except (TypeError, ValueError):
                pass
        elif key in {
            "chunk_config_hash",
            "embedding_identity_hash",
            "section_categories_digest",
        }:
            text = str(val).strip()
            if text:
                out[key] = text
    return out


def content_hash(
    canonical_text: str,
    metadata: dict | None = None,
    *,
    settings: DocumentCoreSettings | None = None,
) -> str:
    fp = metadata_fingerprint(metadata, settings=settings)
    if fp:
        payload = canonical_text + "\n" + json.dumps(fp, sort_keys=True, separators=(",", ":"))
    else:
        payload = canonical_text
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()
