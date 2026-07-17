"""Postgres row-level security helpers — SET LOCAL app.tenant_id per connection."""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.engine import Connection


def set_tenant_local(conn: Connection, tenant_id: str) -> None:
    """Scope the current transaction to a single tenant for RLS policies."""
    tid = (tenant_id or "default").strip() or "default"
    conn.execute(text("SELECT set_config('app.tenant_id', :tid, true)"), {"tid": tid})
