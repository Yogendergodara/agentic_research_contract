"""Apply document_core SQL migrations exactly once."""

from __future__ import annotations

import hashlib
from pathlib import Path

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Connection

_MIGRATIONS_DIR = Path(__file__).resolve().parent.parent / "migrations"
_LOCK_KEY = 1_448_623_993


def _normalized_sql(path: Path) -> str:
    return path.read_text(encoding="utf-8").replace("\r\n", "\n").strip() + "\n"


def migration_checksum(path: Path) -> str:
    return hashlib.sha256(_normalized_sql(path).encode("utf-8")).hexdigest()


def _regclass_exists(conn: Connection, name: str) -> bool:
    return conn.execute(text("SELECT to_regclass(:name) IS NOT NULL"), {"name": name}).scalar_one()


def _column_exists(conn: Connection, table: str, column: str) -> bool:
    return bool(
        conn.execute(
            text(
                """
                SELECT EXISTS (
                    SELECT 1
                    FROM information_schema.columns
                    WHERE table_schema = current_schema()
                      AND table_name = :table_name
                      AND column_name = :column_name
                )
                """
            ),
            {"table_name": table, "column_name": column},
        ).scalar_one()
    )


def _legacy_migration_satisfied(conn: Connection, version: str) -> bool:
    """Detect already-applied legacy migrations before history tracking existed."""
    if version == "001_document_corpus.sql":
        return all(
            _regclass_exists(conn, name)
            for name in ("policy_documents", "document_canonical", "document_chunks")
        )
    if version == "002_policy_registry_status.sql":
        return _column_exists(conn, "policy_documents", "index_status")
    if version == "003_modernbert_embedding_dim.sql":
        dimension = conn.execute(
            text(
                """
                SELECT format_type(a.atttypid, a.atttypmod)
                FROM pg_attribute a
                JOIN pg_class c ON c.oid = a.attrelid
                JOIN pg_namespace n ON n.oid = c.relnamespace
                WHERE n.nspname = current_schema()
                  AND c.relname = 'document_chunks'
                  AND a.attname = 'embedding'
                  AND NOT a.attisdropped
                """
            )
        ).scalar()
        return str(dimension or "") == "vector(768)"
    if version == "004_policy_categories.sql":
        return _regclass_exists(conn, "ix_policy_documents_metadata_categories")
    if version == "005_tombstone_status.sql":
        definition = conn.execute(
            text(
                """
                SELECT pg_get_constraintdef(oid)
                FROM pg_constraint
                WHERE conname = 'policy_documents_index_status_check'
                """
            )
        ).scalar()
        return "deleted" in str(definition or "")
    if version == "006_policy_freshness.sql":
        return _column_exists(conn, "policy_documents", "last_verified_at")
    if version == "007_policy_catalog_vectors.sql":
        return _regclass_exists(conn, "policy_catalog_vectors")
    return False


def _ensure_history_table(conn: Connection) -> None:
    conn.exec_driver_sql(
        """
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version       TEXT PRIMARY KEY,
            checksum      TEXT NOT NULL,
            execution_mode TEXT NOT NULL CHECK (execution_mode IN ('applied', 'baselined')),
            applied_at    TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )


def run_migrations(database_url: str) -> None:
    engine = create_engine(database_url, future=True)
    migration_files = sorted(_MIGRATIONS_DIR.glob("*.sql"))
    try:
        with engine.begin() as conn:
            conn.execute(text("SELECT pg_advisory_xact_lock(:lock_key)"), {"lock_key": _LOCK_KEY})
            _ensure_history_table(conn)
            applied = {
                str(row.version): str(row.checksum)
                for row in conn.execute(
                    text("SELECT version, checksum FROM schema_migrations")
                ).mappings()
            }
            for migration in migration_files:
                version = migration.name
                checksum = migration_checksum(migration)
                previous = applied.get(version)
                if previous is not None:
                    if previous != checksum:
                        raise RuntimeError(
                            f"migration checksum drift: {version}; "
                            "create a new migration instead of editing an applied migration"
                        )
                    continue

                mode = "applied"
                if _legacy_migration_satisfied(conn, version):
                    mode = "baselined"
                else:
                    conn.exec_driver_sql(_normalized_sql(migration))
                conn.execute(
                    text(
                        """
                        INSERT INTO schema_migrations (version, checksum, execution_mode)
                        VALUES (:version, :checksum, :execution_mode)
                        """
                    ),
                    {
                        "version": version,
                        "checksum": checksum,
                        "execution_mode": mode,
                    },
                )
    finally:
        engine.dispose()
