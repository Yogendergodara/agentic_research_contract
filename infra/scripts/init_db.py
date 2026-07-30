#!/usr/bin/env python3
"""Apply db/migrations/*.sql in order."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import psycopg2

ROOT = Path(__file__).resolve().parent.parent
MIGRATIONS_DIR = ROOT / "db" / "migrations"


def main() -> None:
    database_url = os.getenv(
        "DATABASE_URL",
        "postgresql://legalai:legalai@localhost:5435/legalai",
    )
    migration_files = sorted(MIGRATIONS_DIR.glob("*.sql"))
    if not migration_files:
        print(f"No migrations in {MIGRATIONS_DIR}", file=sys.stderr)
        sys.exit(1)

    print(f"Connecting to {database_url.split('@')[-1]} ...")
    conn = None
    for attempt in range(1, 11):
        try:
            conn = psycopg2.connect(database_url)
            break
        except psycopg2.OperationalError as exc:
            print(f"Attempt {attempt}/10 failed: {exc}", file=sys.stderr)
            if attempt == 10:
                sys.exit(1)
            import time
            time.sleep(2)

    try:
        conn.autocommit = True
        with conn.cursor() as cur:
            for migration in migration_files:
                print(f"Applying {migration.name} ...")
                cur.execute(migration.read_text(encoding="utf-8"))
        conn.close()
    except Exception as exc:
        print(f"Migration error: {exc}", file=sys.stderr)
        sys.exit(1)

    print("Migrations applied successfully.")


if __name__ == "__main__":
    main()
