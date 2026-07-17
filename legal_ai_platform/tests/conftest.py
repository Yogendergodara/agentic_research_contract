"""Shared pytest fixtures (auth defaults + PostgreSQL fixtures for document-mcp tests)."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text

from legal_ai_platform.config import get_settings


@pytest.fixture(autouse=True)
def _test_env(monkeypatch):
    monkeypatch.setenv("AUTH_REQUIRED", "false")
    monkeypatch.setenv("DATABASE_URL", "sqlite:///:memory:")
    monkeypatch.setenv("JWT_SECRET", "test-secret")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


# "infra/" hosts the mcp.document_server package imported by
# test_review_gateway.py; it is not installed, so expose it via sys.path.
# NOTE: this shadows the PyPI `mcp` SDK inside the test process (unused here).
_LEGAL_AI_DIR = Path(__file__).resolve().parents[2] / "infra"
if _LEGAL_AI_DIR.is_dir() and str(_LEGAL_AI_DIR) not in sys.path:
    sys.path.insert(0, str(_LEGAL_AI_DIR))

from document_core.db.migrate import run_migrations
from document_core.store.memory_store import reset_store, set_store
from document_core.store.pgvector_store import PgVectorDocumentStore

_PLATFORM_MIGRATION = (
    Path(__file__).resolve().parents[2]
    / "infra"
    / "db"
    / "migrations"
    / "003_platform_session.sql"
)
_PLATFORM_MIGRATION_004 = (
    Path(__file__).resolve().parents[2]
    / "infra"
    / "db"
    / "migrations"
    / "004_matter_episodic_semantic.sql"
)


def _apply_platform_migrations(engine) -> None:
    for migration_path in (_PLATFORM_MIGRATION, _PLATFORM_MIGRATION_004):
        if not migration_path.is_file():
            pytest.skip(f"Platform migration missing: {migration_path}")
        sql = migration_path.read_text(encoding="utf-8")
        with engine.begin() as conn:
            conn.execute(text(sql))


@pytest.fixture(scope="session", autouse=True)
def _database_url_for_platform_tests():
    os.environ.setdefault(
        "DATABASE_URL",
        "postgresql://legalai:legalai@localhost:5435/legalai",
    )
    os.environ.setdefault("DOCUMENT_STORE_BACKEND", "pgvector")
    from document_core.config import get_settings as get_core_settings

    get_core_settings.cache_clear()


@pytest.fixture(scope="session")
def database_url() -> str:
    return os.environ["DATABASE_URL"]


@pytest.fixture(scope="session")
def pg_engine(database_url: str):
    try:
        run_migrations(database_url)
        engine = create_engine(database_url, future=True)
        _apply_platform_migrations(engine)
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"PostgreSQL unavailable at {database_url}: {exc}")
    yield engine
    engine.dispose()


@pytest.fixture
def platform_tables(pg_engine):
    with pg_engine.begin() as conn:
        conn.execute(
            text(
                "TRUNCATE platform_session_turns, platform_sessions, platform_memory, "
                "semantic_facts CASCADE"
            )
        )
    yield


@pytest.fixture(autouse=True)
def pg_document_store(pg_engine, database_url: str):
    from legal_ai_platform.container import reset_container

    with pg_engine.begin() as conn:
        conn.execute(text("TRUNCATE document_chunks, document_canonical, policy_documents CASCADE"))
    reset_store()
    reset_container()
    pg_store = PgVectorDocumentStore(database_url, hybrid_alpha=0.5)
    set_store(pg_store)
    yield pg_store
    reset_store()
    reset_container()
