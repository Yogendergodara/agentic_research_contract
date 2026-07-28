"""C2 — MCP search timing is opt-in (default OFF) and log-only."""

from __future__ import annotations

import logging

import pytest

from document_core.config import DocumentCoreSettings, get_settings
from document_core.store.pgvector_store import _log_search_timing


def test_mcp_search_timing_default_off():
    get_settings.cache_clear()
    assert DocumentCoreSettings().mcp_search_timing_enabled is False


def test_step5_capacity_defaults_are_conservative():
    """Step5 freeze: embed conc=2; timing OFF until an explicit C2 probe."""
    assert DocumentCoreSettings.model_fields["embedding_max_concurrency"].default == 2
    assert DocumentCoreSettings.model_fields["mcp_search_timing_enabled"].default is False


def test_log_search_timing_noop_when_disabled(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv("MCP_SEARCH_TIMING_ENABLED", "false")
    get_settings.cache_clear()
    caplog.set_level(logging.INFO)
    _log_search_timing(tool="search_policy_catalog", embed_ms=1.0, sql_ms=2.0, hits=3)
    assert "mcp_search_timing" not in caplog.text
    get_settings.cache_clear()


def test_log_search_timing_emits_when_enabled(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv("MCP_SEARCH_TIMING_ENABLED", "true")
    get_settings.cache_clear()
    caplog.set_level(logging.INFO)
    _log_search_timing(tool="search_children_scored", embed_ms=12.5, sql_ms=34.0, hits=5)
    assert "mcp_search_timing" in caplog.text
    assert "embed_ms=12.5" in caplog.text
    assert "sql_ms=34.0" in caplog.text
    get_settings.cache_clear()
