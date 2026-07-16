"""Application settings loaded from environment variables."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


def _load_env_files() -> None:
    """Load shared platform config, then infra-local overrides.

    ``legal_ai_platform/.env`` is the canonical source for ``DEEP_RESEARCH_MEMORY_DIR``
    and retrieval knobs. ``infra/.env`` may override auth and local-only settings.
    """
    repo_root = Path(__file__).resolve().parents[3]
    for env_path in (
        repo_root / "legal_ai_platform" / ".env",
        repo_root / "infra" / ".env",
    ):
        if env_path.is_file():
            load_dotenv(env_path, override=False)


_load_env_files()

SERVICE_NAME = "retrieval-mcp"
VERSION = "0.1.0"

InternalStorage = Literal["postgres", "file"]
WebSearchBackend = Literal[
    "duckduckgo",
    "tavily",
    "open-websearch",
    "legal-index",
    "searxng",
    "brave",
    "jina",
]


class Settings(BaseSettings):
    """Runtime configuration for the Retrieval MCP server."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    log_level: str = Field(default="INFO", alias="LOG_LEVEL")
    websearch_base_url: str = Field(
        default="http://searxng:8080",
        alias="WEBSEARCH_BASE_URL",
    )
    internal_storage: InternalStorage = Field(
        default="file",
        alias="INTERNAL_STORAGE",
    )
    internal_storage_dir: str | None = Field(
        default=None,
        alias="INTERNAL_STORAGE_DIR",
    )
    websearch_backend: WebSearchBackend = Field(
        default="searxng",
        alias="WEBSEARCH_BACKEND",
    )
    searxng_fallback_to_duckduckgo: bool = Field(
        default=False,
        alias="SEARXNG_FALLBACK_TO_DUCKDUCKGO",
    )
    # API keys for premium search backends
    tavily_api_key: str = Field(
        default="",
        alias="TAVILY_API_KEY",
    )
    brave_api_key: str = Field(
        default="",
        alias="BRAVE_API_KEY",
    )
    jina_api_key: str = Field(
        default="",
        alias="JINA_API_KEY",
    )
    jina_reader_enabled: bool = Field(
        default=True,
        alias="JINA_READER_ENABLED",
    )
    # Opt-in: the s.jina.ai fallback needs a valid JINA_API_KEY; enabled without
    # one it burns the search budget on 401s whenever searxng returns no hits.
    jina_search_enabled: bool = Field(
        default=False,
        alias="JINA_SEARCH_ENABLED",
    )
    indiankanoon_api_key: str = Field(
        default="",
        alias="INDIANKANOON_API_KEY",
    )
    page_fetch_user_agent: str | None = Field(
        default=None,
        alias="PAGE_FETCH_USER_AGENT",
    )
    # Below this many extracted chars a fetch is flagged degraded — bot-block
    # interstitials and 403 bodies extract to ~100-310 chars, while real short
    # pages (statute sections, brief orders) start around 490.
    page_fetch_min_text_chars: int = Field(
        default=350,
        alias="PAGE_FETCH_MIN_TEXT_CHARS",
    )
    external_timeout_seconds: float = Field(
        default=30.0,
        alias="EXTERNAL_TIMEOUT_SECONDS",
    )
    database_url: str = Field(
        default="postgresql://legalai:legalai@postgres:5432/legalai",
        alias="DATABASE_URL",
    )
    embedding_model: str = Field(
        default="nomic-ai/modernbert-embed-base",
        alias="EMBEDDING_MODEL",
    )
    embedding_truncate_dim: int | None = Field(default=None, alias="EMBEDDING_TRUNCATE_DIM")
    semantic_hybrid_alpha: float = Field(
        default=0.5,
        alias="SEMANTIC_HYBRID_ALPHA",
    )
    # Root for the long-term legal memory (MEMORY.md + linked files). Must match
    # the research agent's DEEP_RESEARCH_MEMORY_DIR so both processes share one
    # memory store (they run on the same host).
    memory_dir: str = Field(
        default="memory",
        alias="DEEP_RESEARCH_MEMORY_DIR",
    )
    # Per-call timeout for each individual DDG site-search task.
    # Kept short so a single blocked engine doesn't hold up the whole fan-out.
    legal_authority_call_timeout: float = Field(
        default=8.0,
        alias="LEGAL_AUTHORITY_CALL_TIMEOUT",
    )
    # Hard budget for the entire LegalAuthoritySearchClient.search() call.
    # After this many seconds we return whatever we have collected so far.
    legal_authority_global_timeout: float = Field(
        default=18.0,
        alias="LEGAL_AUTHORITY_GLOBAL_TIMEOUT",
    )
    # When true, /tools/search (search_type=all) skips the general web backend
    # after legal-authority fan-out — avoids a redundant DuckDuckGo round-trip.
    search_skip_redundant_web: bool = Field(
        default=True,
        alias="SEARCH_SKIP_REDUNDANT_WEB",
    )
    # --- Semantic reranking of live search results ---
    reranker_enabled: bool = Field(
        default=False,
        alias="RERANKER_ENABLED",
    )
    # "local" = in-process sentence-transformers cosine (fast, ~300 ms/pool on CPU);
    # "ollama" = Ollama-served model (higher quality, needs GPU to be fast).
    reranker_provider: str = Field(
        default="local",
        alias="RERANKER_PROVIDER",
    )
    reranker_model: str = Field(
        default="bge-m3",
        alias="RERANKER_MODEL",
    )
    ollama_base_url: str = Field(
        default="http://localhost:11434",
        alias="OLLAMA_BASE_URL",
    )
    # How many top candidates (post-dedupe, post-authority-boost) to rerank.
    reranker_pool_size: int = Field(
        default=25,
        alias="RERANKER_POOL_SIZE",
    )
    reranker_timeout: float = Field(
        default=8.0,
        alias="RERANKER_TIMEOUT",
    )
    # Blend weight for the semantic score; the remainder keeps the existing
    # heuristic score (engine position + authority boost).
    reranker_weight: float = Field(
        default=0.55,
        alias="RERANKER_WEIGHT",
    )


@lru_cache
def get_settings() -> Settings:
    """Return cached settings singleton."""
    return Settings()
