"""IDX-R3 / R4 content_hash flags (default OFF — production safe)."""

from __future__ import annotations

from document_core.config import DocumentCoreSettings, get_settings
from document_core.indexer.parent_child import CHUNK_VERSION
from document_core.store.content_hash import (
    CONTENT_HASH_SCHEMA_VERSION,
    content_hash,
    enrich_content_hash_metadata,
    section_categories_digest,
)


def setup_function() -> None:
    get_settings.cache_clear()


def teardown_function() -> None:
    get_settings.cache_clear()


def test_flags_off_preserves_legacy_hash_keys() -> None:
    settings = DocumentCoreSettings(
        content_hash_include_chunk_config=False,
        content_hash_include_section_categories=False,
    )
    body = "Payment terms are net thirty."
    meta = {
        "categories": ["payment"],
        "policy_type": "policy",
        "chunk_version": CHUNK_VERSION,
    }
    # Extra R3 fields present in metadata must NOT affect hash when flags OFF.
    noisy = {
        **meta,
        "chunk_config_hash": "deadbeef",
        "embedding_identity_hash": "cafebabe",
        "content_hash_schema_version": CONTENT_HASH_SCHEMA_VERSION,
    }
    assert content_hash(body, meta, settings=settings) == content_hash(
        body, noisy, settings=settings
    )


def test_r3_flag_on_chunk_config_changes_hash() -> None:
    body = "Payment terms are net thirty."
    base_meta = {
        "categories": ["payment"],
        "policy_type": "policy",
        "chunk_version": CHUNK_VERSION,
    }
    s700 = DocumentCoreSettings(
        content_hash_include_chunk_config=True,
        content_hash_include_section_categories=False,
        child_chunk_max_chars=700,
    )
    s900 = DocumentCoreSettings(
        content_hash_include_chunk_config=True,
        content_hash_include_section_categories=False,
        child_chunk_max_chars=900,
    )
    m700 = enrich_content_hash_metadata(base_meta, settings=s700, parents=[])
    m900 = enrich_content_hash_metadata(base_meta, settings=s900, parents=[])
    assert m700["chunk_config_hash"] != m900["chunk_config_hash"]
    assert content_hash(body, m700, settings=s700) != content_hash(
        body, m900, settings=s900
    )


def test_r3_flag_on_includes_schema_version() -> None:
    settings = DocumentCoreSettings(content_hash_include_chunk_config=True)
    enriched = enrich_content_hash_metadata(
        {"chunk_version": CHUNK_VERSION},
        settings=settings,
        parents=[],
    )
    assert enriched["content_hash_schema_version"] == CONTENT_HASH_SCHEMA_VERSION
    assert enriched["chunk_config_hash"]
    assert enriched["embedding_identity_hash"]


def test_r4_section_digest_changes_when_tags_move() -> None:
    settings = DocumentCoreSettings(
        content_hash_include_chunk_config=False,
        content_hash_include_section_categories=True,
    )
    body = "Same body"
    base = {"categories": ["payment", "liability"], "chunk_version": CHUNK_VERSION}
    d1 = section_categories_digest(
        [("1", ["payment"]), ("2", ["liability"])]
    )
    d2 = section_categories_digest(
        [("1", ["liability"]), ("2", ["payment"])]
    )
    assert d1 != d2
    h1 = content_hash(body, {**base, "section_categories_digest": d1}, settings=settings)
    h2 = content_hash(body, {**base, "section_categories_digest": d2}, settings=settings)
    assert h1 != h2


def test_enrich_noop_when_flags_off() -> None:
    settings = DocumentCoreSettings(
        content_hash_include_chunk_config=False,
        content_hash_include_section_categories=False,
    )
    meta = {"chunk_version": CHUNK_VERSION, "categories": ["payment"]}
    assert enrich_content_hash_metadata(meta, settings=settings, parents=[]) == meta
