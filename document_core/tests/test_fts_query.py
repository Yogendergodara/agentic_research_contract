"""Unit tests for FTS-2 query shaping (kill-switched modes)."""

from document_core.search.fts_query import (
    compact_fts_query,
    extract_fts_terms,
    fts_tsquery_sql,
    normalize_fts_query_for_mode,
)


def test_extract_fts_terms_stable_unique_and_capped():
    q = "Limitation of Liability liability CAP liability twelve months fees"
    assert extract_fts_terms(q, max_terms=4) == [
        "limitation",
        "liability",
        "cap",
        "twelve",
    ]


def test_compact_fts_query_joins_terms():
    assert compact_fts_query("Total liability shall not exceed fees", max_terms=3) == (
        "total liability shall"
    )


def test_normalize_plain_unchanged():
    raw = "limitation of liability indemnity"
    assert normalize_fts_query_for_mode(raw, "plain") == raw


def test_normalize_websearch_unchanged():
    raw = "limitation of liability"
    assert normalize_fts_query_for_mode(raw, "websearch") == raw


def test_normalize_or_terms_builds_or_query():
    raw = "Limitation of Liability and indemnity caps"
    out = normalize_fts_query_for_mode(raw, "or_terms", max_terms=5)
    assert out == "limitation OR liability OR and OR indemnity OR caps"


def test_normalize_or_terms_empty_returns_empty():
    assert normalize_fts_query_for_mode("   ", "or_terms") == ""
    assert normalize_fts_query_for_mode("!!", "or_terms") == "!!"


def test_fts_tsquery_sql_modes():
    assert "plainto_tsquery" in fts_tsquery_sql("plain")
    assert "websearch_to_tsquery" in fts_tsquery_sql("websearch")
    assert "websearch_to_tsquery" in fts_tsquery_sql("or_terms")
    # unknown → plain safety
    assert "plainto_tsquery" in fts_tsquery_sql("weird")  # type: ignore[arg-type]


def test_document_core_fts_defaults_off():
    from document_core.config import DocumentCoreSettings

    assert DocumentCoreSettings.model_fields["fts_query_mode"].default == "plain"
    assert DocumentCoreSettings.model_fields["fts_query_max_terms"].default == 12
