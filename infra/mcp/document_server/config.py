"""Runtime configuration for the Document MCP server."""

from __future__ import annotations

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

SERVICE_NAME = "document-mcp"
VERSION = "0.1.0"

MCP_CAPABILITIES = [
    "search_request_metadata",
    "search_policy_by_categories",
    "search_policy_catalog",
    "structured_sections_ingest",
    "verify_quote",
    "index_generation_state",
    "review_index_leases",
    "index_generation_cutover",
    "policy_sync_manifest",
]


def resolve_build_id() -> str:
    """Build id for /health — env override, git short SHA, or dev timestamp."""
    import os
    from datetime import datetime, timezone

    explicit = (os.environ.get("DOCUMENT_MCP_BUILD_ID") or "").strip()
    if explicit:
        return explicit

    import subprocess

    for repo in (
        os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
        os.getcwd(),
    ):
        try:
            result = subprocess.run(
                ["git", "-C", repo, "rev-parse", "--short", "HEAD"],
                capture_output=True,
                text=True,
                check=False,
                timeout=2,
            )
            sha = (result.stdout or "").strip()
            if result.returncode == 0 and sha:
                return sha
        except (OSError, subprocess.SubprocessError):
            continue

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return f"{VERSION}-dev-{stamp}"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    log_level: str = Field(default="INFO", alias="LOG_LEVEL")
    database_url: str | None = Field(default=None, alias="DATABASE_URL")
    document_store_backend: str = Field(default="pgvector", alias="DOCUMENT_STORE_BACKEND")
    search_backend: str = Field(default="lexical", alias="SEARCH_BACKEND")
    # M2a — timeout-bounded SentenceTransformer warm at startup (default ON).
    mcp_embed_warmup_enabled: bool = Field(
        default=True, alias="MCP_EMBED_WARMUP_ENABLED"
    )
    mcp_embed_warmup_timeout_seconds: float = Field(
        default=45.0, alias="MCP_EMBED_WARMUP_TIMEOUT_SECONDS"
    )
    # M2b / Step5 — dedicated asyncio.to_thread pool.
    # Default 8; 12 is the production-safe experiment ceiling after a C2 wait-bound probe.
    mcp_to_thread_workers: int = Field(default=8, alias="MCP_TO_THREAD_WORKERS")


def bounded_thread_workers(value: int) -> int:
    """Clamp the MCP to_thread pool to the Step5 production-safe range."""
    return max(1, min(int(value), 12))


@lru_cache
def get_settings() -> Settings:
    return Settings()
