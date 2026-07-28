"""Canonical index fingerprint helpers (P0-3 / IDX-R2a / IDX-R6)."""

from __future__ import annotations

import hashlib
import json
import logging
import os
from typing import Any

from document_core.config import DocumentCoreSettings, get_settings
from document_core.indexer.parent_child import CHUNK_VERSION, SUBJECT_PREFIX_VERSION
from document_core.services.category_expansion import (
    EXPANSION_MAP_VERSION,
    expansion_map_fingerprint,
)
from document_core.services.keyword_registry import (
    KEYWORD_REGISTRY_VERSION,
    keyword_registry_hash,
)

logger = logging.getLogger(__name__)

FINGERPRINT_SCHEMA_VERSION = 1
_unresolved_revision_warned = False

# IDX-R2 material fields — hard-fail / stale-risk only on these (not ingest_code_sha).
MATERIAL_FINGERPRINT_KEYS: tuple[str, ...] = (
    "embedding_model",
    "embedding_dim",
    "embedding_revision",
    "embedding_truncate_dim",
    "chunk_version",
    "chunk_config_hash",
    "subject_prefix_version",
    "taxonomy_version",
    "keyword_registry_hash",
)

# Not part of material identity / fingerprint_hash stability across clone marker.
_FINGERPRINT_HASH_EXCLUDE = frozenset({"index_generation", "clone_source_generation"})


def _stable_hash(value: Any) -> str:
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def try_huggingface_model_revision(model_name: str) -> tuple[str | None, bool]:
    """Return (revision_sha, hf_stack_available). Never raises."""
    try:
        from huggingface_hub import model_info
    except ImportError:
        return None, False
    try:
        info = model_info(model_name)
        sha = getattr(info, "sha", None)
        if sha:
            return str(sha), True
        return None, True
    except Exception as exc:  # noqa: BLE001
        logger.debug("huggingface model_info failed for %s: %s", model_name, exc)
        return None, True


def resolve_embedding_revision(
    *,
    settings: DocumentCoreSettings | None = None,
    embedding_revision: str | None = None,
) -> str:
    """IDX-R6: explicit → env → HF digest → stable unresolved:<model>:<dim>."""
    global _unresolved_revision_warned
    cfg = settings or get_settings()
    explicit = (embedding_revision or "").strip()
    if explicit and explicit not in {"unpinned", "latest"}:
        return explicit
    env_rev = (os.environ.get("EMBEDDING_REVISION") or "").strip()
    if env_rev and env_rev not in {"unpinned", "latest"}:
        return env_rev

    model = str(cfg.embedding_model or "unknown")
    dim = int(cfg.embedding_dim)
    hf_rev, _hf_available = try_huggingface_model_revision(model)
    if hf_rev:
        return hf_rev

    unresolved = f"unresolved:{model}:{dim}"
    if not _unresolved_revision_warned:
        _unresolved_revision_warned = True
        logger.warning(
            "embedding_revision unresolved; using stable fallback %s "
            "(set EMBEDDING_REVISION or install huggingface_hub for digest)",
            unresolved,
        )
    return unresolved


def assert_embedding_revision_for_cutover(
    fingerprint: dict[str, Any],
    *,
    settings: DocumentCoreSettings | None = None,
) -> None:
    """IDX-R6 prod cutover: refuse literal unpinned/latest; unresolved: is allowed."""
    cfg = settings or get_settings()
    if str(getattr(cfg, "index_cutover_profile", "dev") or "dev") != "prod":
        return
    revision = str(fingerprint.get("embedding_revision") or "").strip()
    if not revision or revision in {"unpinned", "latest"}:
        raise ValueError(
            "index_cutover_profile=prod forbids embedding_revision="
            f"{revision!r}; set EMBEDDING_REVISION or allow unresolved:<model>:<dim>"
        )


def material_fingerprint_fields(fingerprint: dict[str, Any]) -> dict[str, Any]:
    return {key: fingerprint.get(key) for key in MATERIAL_FINGERPRINT_KEYS}


def material_fingerprint_delta(
    prior: dict[str, Any] | None,
    current: dict[str, Any] | None,
) -> dict[str, tuple[Any, Any]]:
    """Return material keys whose values differ between prior and current fingerprints."""
    left = material_fingerprint_fields(prior or {})
    right = material_fingerprint_fields(current or {})
    delta: dict[str, tuple[Any, Any]] = {}
    for key in MATERIAL_FINGERPRINT_KEYS:
        if left.get(key) != right.get(key):
            delta[key] = (left.get(key), right.get(key))
    return delta


def material_clone_stale_block_reason(
    prior: dict[str, Any] | None,
    target: dict[str, Any] | None,
    *,
    block_enabled: bool,
) -> str | None:
    """IDX-R2b: material delta + clone marker ⇒ activate must not proceed when enabled."""
    if not block_enabled:
        return None
    target_fp = target or {}
    if target_fp.get("clone_source_generation") is None:
        return None
    delta = material_fingerprint_delta(prior, target_fp)
    if not delta:
        return None
    return (
        "material_clone_stale: fingerprint material fields changed while generation "
        f"was cloned from {target_fp.get('clone_source_generation')}; "
        f"delta={sorted(delta.keys())}. Re-run with replace_policies=True "
        "(see INDEX_CUTOVER_RUNBOOK.md)."
    )


def corpus_manifest_hash_from_policies(policies: list[Any]) -> str:
    """Stable hash of governed manifests when present; empty if none."""
    parts: list[str] = []
    for policy in policies:
        manifest = getattr(policy, "manifest", None)
        if manifest is None:
            continue
        parts.append(
            f"{manifest.policy_ref}:{manifest.source_checksum}:{manifest.corpus_version}"
        )
    if not parts:
        return ""
    return hashlib.sha256("|".join(sorted(parts)).encode("utf-8")).hexdigest()


def chunk_config_payload(settings: DocumentCoreSettings | None = None) -> dict[str, Any]:
    """Canonical chunk-config dict shared by fingerprint and content_hash (IDX-R3)."""
    cfg = settings or get_settings()
    return {
        "child_chunk_max_chars": cfg.child_chunk_max_chars,
        "child_chunk_overlap_sentences": cfg.child_chunk_overlap_sentences,
        "subject_prefix_enabled": bool(getattr(cfg, "subject_prefix_enabled", False)),
        "subject_prefix_version": int(SUBJECT_PREFIX_VERSION),
    }


def chunk_config_hash(settings: DocumentCoreSettings | None = None) -> str:
    return _stable_hash(chunk_config_payload(settings))


def embedding_identity_payload(
    settings: DocumentCoreSettings | None = None,
    *,
    embedding_revision: str | None = None,
) -> dict[str, Any]:
    cfg = settings or get_settings()
    revision = resolve_embedding_revision(
        settings=cfg,
        embedding_revision=embedding_revision,
    )
    return {
        "embedding_model": cfg.embedding_model,
        "embedding_dim": cfg.embedding_dim,
        "embedding_revision": revision,
        "embedding_truncate_dim": cfg.embedding_truncate_dim,
    }


def embedding_identity_hash(
    settings: DocumentCoreSettings | None = None,
    *,
    embedding_revision: str | None = None,
) -> str:
    return _stable_hash(
        embedding_identity_payload(settings, embedding_revision=embedding_revision)
    )


def build_index_fingerprint(
    *,
    settings: DocumentCoreSettings | None = None,
    corpus_manifest_hash: str = "",
    ingest_code_sha: str = "",
    embedding_revision: str = "unpinned",
    index_generation: int | None = None,
) -> dict[str, Any]:
    cfg = settings or get_settings()
    chunk_config = chunk_config_payload(cfg)
    tagger_config = {
        "enabled": cfg.category_tagger_enabled,
        "mode": cfg.category_tagger_mode,
        "model": cfg.category_tagger_model,
        "batch_size": cfg.category_tagger_batch_size,
        "max_tags_per_section": cfg.category_tagger_max_tags_per_section,
    }
    resolved_revision = resolve_embedding_revision(
        settings=cfg,
        embedding_revision=embedding_revision,
    )
    manifest = (
        corpus_manifest_hash
        or (os.environ.get("CORPUS_MANIFEST_HASH") or "").strip()
        or ""
    )
    code_sha = (
        ingest_code_sha
        or (os.environ.get("INGEST_CODE_SHA") or "").strip()
        or ""
    )
    fingerprint: dict[str, Any] = {
        "fingerprint_schema_version": FINGERPRINT_SCHEMA_VERSION,
        "chunker_id": "parent_child",
        "chunk_version": int(CHUNK_VERSION),
        "chunk_config_hash": _stable_hash(chunk_config),
        "subject_prefix_version": int(SUBJECT_PREFIX_VERSION),
        "subject_prefix_enabled": bool(getattr(cfg, "subject_prefix_enabled", False)),
        "embedding_provider": "huggingface",
        "embedding_model": cfg.embedding_model,
        "embedding_revision": resolved_revision,
        "embedding_dim": cfg.embedding_dim,
        "embedding_truncate_dim": cfg.embedding_truncate_dim,
        "embedding_input_preparation_version": "1.0",
        "distance_metric": "cosine",
        "normalize_embeddings": True,
        "child_chunk_max_chars": cfg.child_chunk_max_chars,
        "child_chunk_overlap_sentences": cfg.child_chunk_overlap_sentences,
        "taxonomy_version": "1.0",
        "keyword_registry_version": KEYWORD_REGISTRY_VERSION,
        "keyword_registry_hash": keyword_registry_hash(),
        "category_expansion_version": EXPANSION_MAP_VERSION,
        "category_expansion_fingerprint": expansion_map_fingerprint(),
        "category_tagger_config_hash": _stable_hash(tagger_config),
        "metadata_schema_version": "1.0",
        "catalog_builder_version": "1.0",
        "corpus_manifest_hash": manifest,
        "ingest_code_sha": code_sha,
    }
    if index_generation is not None:
        fingerprint["index_generation"] = int(index_generation)
    return fingerprint


def fingerprint_hash(fingerprint: dict[str, Any]) -> str:
    """Hash fingerprint fields except generation identity and clone marker."""
    payload = {
        key: value
        for key, value in fingerprint.items()
        if key not in _FINGERPRINT_HASH_EXCLUDE
    }
    return _stable_hash(payload)
