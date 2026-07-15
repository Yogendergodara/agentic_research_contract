"""Tests for retrieval TTL cache."""

import time
from unittest.mock import patch

from deep_research_from_scratch.retrieval_cache import (
    clear_cache,
    get_cached,
    query_key,
    set_cached,
    statute_key,
)


def setup_function():
    clear_cache()


def test_statute_key_format():
    assert statute_key("BNS", "438") == "statute:bns:438"


def test_cache_hit_and_miss(monkeypatch):
    monkeypatch.setattr(
        "deep_research_from_scratch.retrieval_cache.app_config.ENABLE_RETRIEVAL_CACHE",
        True,
    )
    key = query_key("Section 438 BNS")
    assert get_cached(key) is None
    set_cached(key, {"hits": [], "sources": []}, category="query")
    assert get_cached(key) is not None


def test_cache_respects_ttl(monkeypatch):
    monkeypatch.setattr(
        "deep_research_from_scratch.retrieval_cache.app_config.ENABLE_RETRIEVAL_CACHE",
        True,
    )
    monkeypatch.setattr(
        "deep_research_from_scratch.retrieval_cache.app_config.RETRIEVAL_CACHE_TTL_QUERY",
        1,
    )
    key = query_key("test query ttl")
    set_cached(key, {"value": 1}, category="query")
    assert get_cached(key) is not None
    time.sleep(1.1)
    assert get_cached(key) is None


def test_cache_disabled(monkeypatch):
    monkeypatch.setattr(
        "deep_research_from_scratch.retrieval_cache.app_config.ENABLE_RETRIEVAL_CACHE",
        False,
    )
    key = query_key("disabled")
    set_cached(key, {"value": 1})
    assert get_cached(key) is None
