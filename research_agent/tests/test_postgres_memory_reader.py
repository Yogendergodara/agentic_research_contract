"""Postgres memory reader resilience when DATABASE_URL is misconfigured."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from sqlalchemy.exc import OperationalError

from deep_research_from_scratch.postgres_memory_reader import (
    fetch_matter_turns,
    fetch_semantic_facts_sync,
)


def test_fetch_semantic_facts_returns_empty_on_db_error():
    mock_engine = MagicMock()
    mock_engine.connect.side_effect = OperationalError("stmt", {}, Exception("auth failed"))
    with patch(
        "deep_research_from_scratch.postgres_memory_reader._get_engine",
        return_value=mock_engine,
    ):
        facts = fetch_semantic_facts_sync("default", None, "What is bail?")
    assert facts == []


def test_fetch_matter_turns_returns_empty_on_db_error():
    mock_engine = MagicMock()
    mock_engine.connect.side_effect = OperationalError("stmt", {}, Exception("auth failed"))
    with patch(
        "deep_research_from_scratch.postgres_memory_reader._get_engine",
        return_value=mock_engine,
    ):
        rows = fetch_matter_turns("default", "matter-1")
    assert rows == []
