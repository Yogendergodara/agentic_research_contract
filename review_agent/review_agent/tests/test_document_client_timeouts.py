"""MCP client per-path timeout mapping."""

from review_agent.clients.document_client import DocumentMCPClient
from review_agent.config import get_settings


def test_sync_policies_uses_extended_timeout() -> None:
    client = DocumentMCPClient("http://localhost:8003")
    assert client._timeout_for("/tools/sync_policies") == 900.0


def test_search_timeout_reads_settings(monkeypatch) -> None:
    monkeypatch.setenv("DOCUMENT_MCP_SEARCH_TIMEOUT_SECONDS", "15")
    get_settings.cache_clear()
    client = DocumentMCPClient("http://localhost:8003")
    assert client._search_timeout == 15.0
    assert client._timeout_for("/tools/search_policy_catalog") == 15.0
    get_settings.cache_clear()


def test_explicit_search_timeout_overrides_settings(monkeypatch) -> None:
    monkeypatch.setenv("DOCUMENT_MCP_SEARCH_TIMEOUT_SECONDS", "15")
    get_settings.cache_clear()
    client = DocumentMCPClient("http://localhost:8003", search_timeout_seconds=45.0)
    assert client._timeout_for("/tools/search_policy") == 45.0
    get_settings.cache_clear()
