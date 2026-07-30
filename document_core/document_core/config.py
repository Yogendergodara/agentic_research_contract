"""Runtime configuration for document_core (store + search backends)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_ENV_FILE = Path(__file__).resolve().parent.parent / ".env"


class DocumentCoreSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(_ENV_FILE),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    document_store_backend: Literal["pgvector"] = "pgvector"
    database_url: str | None = None
    search_backend: Literal["lexical", "hybrid"] = "lexical"
    search_hybrid_alpha: float = 0.5
    retrieval_recall_top_k: int = 20
    retrieval_final_top_k: int = 10
    reranker_enabled: bool = True
    reranker_backend: Literal["lexical", "cross_encoder", "tei", "http"] = "cross_encoder"
    reranker_model: str = "BAAI/bge-reranker-v2-m3"
    reranker_base_url: str | None = None
    reranker_api_key: str | None = None
    reranker_timeout_seconds: float = 30.0
    # When tei/http fails, fall back to local CrossEncoder if sentence-transformers is installed.
    reranker_fallback_local: bool = True
    reranker_max_passage_chars: int = 2000
    reranker_fusion_retrieval_weight: float = 0.10
    embedding_model: str = "nomic-ai/modernbert-embed-base"
    embedding_enabled: bool = True
    # local = SentenceTransformer; openai = /v1/embeddings; tei = TEI /embed
    embedding_backend: Literal["local", "openai", "tei"] = "local"
    embedding_base_url: str | None = None
    embedding_api_key: str | None = None
    embedding_timeout_seconds: float = 60.0
    embedding_dim: int = 768
    embedding_truncate_dim: int | None = None
    # M3 — max concurrent encode calls (threading.Semaphore).
    # Default 2. Set 0 for unlimited (legacy / emergency). Env: EMBEDDING_MAX_CONCURRENCY
    embedding_max_concurrency: int = 2
    # C2 — log embed_ms/sql_ms for search paths (default OFF; staging diagnosis only).
    # Env: MCP_SEARCH_TIMING_ENABLED
    mcp_search_timing_enabled: bool = False
    # FTS-2 — query parser for policy child FTS (default plain = legacy AND).
    # Env: FTS_QUERY_MODE=plain|websearch|or_terms
    # Kill-switch: FTS_QUERY_MODE=plain
    fts_query_mode: Literal["plain", "websearch", "or_terms"] = "plain"
    # Max terms when FTS_QUERY_MODE=or_terms (and shared with compact helpers).
    fts_query_max_terms: int = 12
    policy_stale_days: int = 0
    category_tagger_enabled: bool = True
    category_tagger_mode: Literal["auto", "llm", "keyword"] = "llm"
    category_tagger_model: str = "mistral-small-latest"
    # Min sections per LLM call when a policy must be split; smaller policies use one call.
    category_tagger_batch_size: int = 10
    category_tagger_whole_policy_enabled: bool = True
    category_tagger_whole_policy_max_chars: int = 32_000
    category_tagger_max_section_chars: int = 2000
    category_tagger_max_tags_per_section: int = 5
    category_tagger_temperature: float = 0.0
    category_tagger_llm_timeout_seconds: float = 120.0
    child_chunk_max_chars: int = 700
    child_chunk_overlap_sentences: int = 2
    # Phase A A2 — default off until counsel-confirmed H2 A/B; enable for rebuilds.
    subject_prefix_enabled: bool = False
    category_search_boost: float = 0.15
    policy_profiler_enabled: bool = True
    policy_profiler_mode: Literal["auto", "llm", "keyword", "off"] = "llm"
    policy_profiler_model: str = "mistral-small-latest"
    policy_profiler_max_body_chars: int = 4000
    policy_profiler_sample_mode: Literal["head", "representative"] = "representative"
    policy_profiler_intro_chars: int = 800
    policy_profiler_min_section_sample_chars: int = 200
    policy_profiler_max_section_sample_chars: int = 500
    tag_quality_max_broad_only_section_pct: float = 0.35
    tag_quality_min_sections_for_ratio: int = 3
    tag_quality_uniform_stamp_threshold: float = 0.80
    # Phase A SYNC-1: comma-separated tenant allowlist that always requires manifests.
    # Empty default keeps Java/legacy sync unbroken.
    policy_sync_require_manifest_tenants: str = ""
    # IDX-R2b: fail activate when material fingerprint changed but generation was cloned
    # (stale embeddings under new fingerprint). Default OFF until staging proves.
    index_activate_block_material_clone_stale: bool = False
    # Refuse incremental sync (replace_policies=False) when material fingerprint would change.
    # Default OFF; prefer runbook. Enable for prod cutover windows.
    index_sync_require_replace_on_material_delta: bool = False
    # IDX-R6: cutover profile — prod refuses literal unpinned embedding_revision at begin.
    index_cutover_profile: Literal["dev", "staging", "prod"] = "dev"
    # IDX-R3: include chunk_config + embedding identity in content_hash. Default OFF —
    # enable only for staging/prod rebuild windows (forces re-ingest).
    content_hash_include_chunk_config: bool = False
    # IDX-R4: include per-section category digest in content_hash. Default OFF —
    # prefer campaign replace_policies for retags.
    content_hash_include_section_categories: bool = False

    @field_validator("embedding_truncate_dim", mode="before")
    @classmethod
    def empty_truncate_dim(cls, value: object) -> object:
        if value == "" or value is None:
            return None
        return value

    @field_validator("embedding_max_concurrency", mode="before")
    @classmethod
    def coerce_embed_concurrency(cls, value: object) -> object:
        if value == "" or value is None:
            return 2
        return value


@lru_cache
def get_settings() -> DocumentCoreSettings:
    return DocumentCoreSettings()
