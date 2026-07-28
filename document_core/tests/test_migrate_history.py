"""Migration runner must baseline/apply once and refuse checksum drift."""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import text

from document_core.db.migrate import migration_checksum, run_migrations


def test_migrations_are_tracked_and_not_replayed(pg_engine, database_url: str) -> None:
    run_migrations(database_url)
    with pg_engine.connect() as conn:
        rows = list(
            conn.execute(
                text("SELECT version, checksum, execution_mode FROM schema_migrations ORDER BY version")
            ).mappings()
        )
    assert rows, "expected schema_migrations history rows"
    versions = [row["version"] for row in rows]
    assert "008_index_generations.sql" in versions

    before = {row["version"]: (row["checksum"], row["execution_mode"]) for row in rows}
    run_migrations(database_url)
    with pg_engine.connect() as conn:
        after_rows = list(
            conn.execute(
                text("SELECT version, checksum, execution_mode FROM schema_migrations ORDER BY version")
            ).mappings()
        )
    after = {row["version"]: (row["checksum"], row["execution_mode"]) for row in after_rows}
    assert before == after


def test_migration_checksum_is_stable() -> None:
    migrations_dir = Path(__file__).resolve().parents[1] / "document_core" / "migrations"
    path = migrations_dir / "008_index_generations.sql"
    assert path.exists()
    first = migration_checksum(path)
    second = migration_checksum(path)
    assert first == second
    assert len(first) == 64
