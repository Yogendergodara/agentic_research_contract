from __future__ import annotations

from document_core.config import DocumentCoreSettings
from document_core.services.index_fingerprint import (
    assert_embedding_revision_for_cutover,
    build_index_fingerprint,
    corpus_manifest_hash_from_policies,
    fingerprint_hash,
    material_clone_stale_block_reason,
    material_fingerprint_delta,
    resolve_embedding_revision,
)


def test_fingerprint_hash_excludes_generation_identity() -> None:
    first = build_index_fingerprint(index_generation=1)
    second = build_index_fingerprint(index_generation=2)
    assert first["index_generation"] != second["index_generation"]
    assert fingerprint_hash(first) == fingerprint_hash(second)


def test_chunk_version_changes_fingerprint_hash() -> None:
    first = build_index_fingerprint()
    second = {**first, "chunk_version": int(first["chunk_version"]) + 1}
    assert fingerprint_hash(first) != fingerprint_hash(second)


def test_embedding_revision_uses_stable_unresolved_fallback() -> None:
    fingerprint = build_index_fingerprint()
    # May be HF sha when hub available; otherwise unresolved:
    rev = fingerprint["embedding_revision"]
    assert rev not in {"unpinned", "latest", ""}
    assert "unpinned" not in rev


def test_resolve_embedding_revision_prefers_env(monkeypatch) -> None:
    monkeypatch.setenv("EMBEDDING_REVISION", "abc123deadbeef")
    assert resolve_embedding_revision() == "abc123deadbeef"


def test_material_fingerprint_delta_ignores_ingest_code_sha() -> None:
    prior = build_index_fingerprint()
    current = {**prior, "ingest_code_sha": "changed", "corpus_manifest_hash": "m2"}
    assert material_fingerprint_delta(prior, current) == {}


def test_material_fingerprint_delta_detects_embed_dim() -> None:
    prior = build_index_fingerprint()
    current = {**prior, "embedding_dim": int(prior["embedding_dim"]) + 1}
    delta = material_fingerprint_delta(prior, current)
    assert "embedding_dim" in delta


def test_material_clone_stale_block_when_enabled() -> None:
    prior = build_index_fingerprint()
    target = {
        **prior,
        "embedding_dim": int(prior["embedding_dim"]) + 1,
        "clone_source_generation": 3,
    }
    assert material_clone_stale_block_reason(prior, target, block_enabled=False) is None
    reason = material_clone_stale_block_reason(prior, target, block_enabled=True)
    assert reason is not None
    assert "material_clone_stale" in reason
    assert "replace_policies=True" in reason


def test_material_clone_stale_allows_full_rebuild_without_clone_marker() -> None:
    prior = build_index_fingerprint()
    target = {**prior, "embedding_dim": int(prior["embedding_dim"]) + 1}
    assert (
        material_clone_stale_block_reason(prior, target, block_enabled=True) is None
    )


def test_prod_cutover_rejects_literal_unpinned() -> None:
    settings = DocumentCoreSettings(index_cutover_profile="prod")
    try:
        assert_embedding_revision_for_cutover(
            {"embedding_revision": "unpinned"},
            settings=settings,
        )
        raised = False
    except ValueError:
        raised = True
    assert raised


def test_prod_cutover_allows_unresolved() -> None:
    settings = DocumentCoreSettings(index_cutover_profile="prod")
    assert_embedding_revision_for_cutover(
        {"embedding_revision": "unresolved:model:768"},
        settings=settings,
    )


def test_corpus_manifest_hash_from_policies() -> None:
    class _M:
        policy_ref = "p1"
        source_checksum = "a" * 64
        corpus_version = "v1"

    class _P:
        manifest = _M()

    class _Bare:
        manifest = None

    assert corpus_manifest_hash_from_policies([_Bare()]) == ""
    digest = corpus_manifest_hash_from_policies([_P()])
    assert len(digest) == 64
