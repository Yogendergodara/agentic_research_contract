"""Platform configuration loaded from environment variables."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

# Always resolve legal_ai_platform/.env regardless of process working directory.
_ENV_FILE = Path(__file__).resolve().parent.parent.parent / ".env"


class PlatformSettings(BaseSettings):
    """Runtime settings for the Legal AI Platform."""

    model_config = SettingsConfigDict(
        env_file=str(_ENV_FILE),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    retrieval_server_url: str = "http://localhost:8001"
    # Legal-authority fan-out can take ~15–20s; keep above LEGAL_AUTHORITY_GLOBAL_TIMEOUT.
    retrieval_timeout_seconds: float = 60.0
    retrieval_max_retries: int = 3
    document_server_url: str = "http://localhost:8003"
    document_timeout_seconds: float = 60.0
    document_max_retries: int = 3
    reasoning_server_url: str = "http://localhost:8004"
    reasoning_timeout_seconds: float = 120.0
    reasoning_max_retries: int = 2
    document_sync_timeout_seconds: float = 300.0  # per-policy sync_policies HTTP timeout; raise via env for huge pastes
    # Phase 5 — fail fast before Case 4 adhoc ingest when Document MCP is down
    adhoc_mcp_health_gate_enabled: bool = True
    document_mcp_health_timeout_seconds: float = 5.0
    legal_search_backend: str = "custom"
    # Upper bound on a single agent run. 45 s enforces the <30 s target with margin.
    agent_timeout_seconds: float = 45.0
    platform_host: str = "0.0.0.0"
    platform_port: int = 8000
    platform_log_level: str = "INFO"
    # When true, serve over HTTPS with HTTP/2 via Hypercorn (requires TLS cert + key).
    platform_http2: bool = False
    platform_ssl_certfile: str = ""
    platform_ssl_keyfile: str = ""
    database_url: str = "sqlite:///./legal_ai_platform.db"
    jwt_secret: str = "change-me-in-production"
    jwt_expire_minutes: int = 60 * 24
    auth_required: bool = True
    dev_anonymous_user_id: str = "dev-anonymous"
    dev_anonymous_tenant_id: str | None = "demo-tenant"

    platform_session_dir: str = "memory/sessions"
    session_store_backend: Literal["file", "postgres"] = "file"
    session_transcript_load_limit: int = 500
    session_transcript_max_turns: int = 20
    memory_store_backend: Literal["mcp", "postgres"] = "mcp"
    platform_owns_long_term_memory: bool = True
    platform_owns_session: bool = True
    session_memory_max_hits: int = 5
    session_delete_legacy_research_files: bool = True

    # Review lane: small LLM intent router on registry key "review"
    review_intent_llm_enabled: bool = True
    review_intent_llm_timeout_seconds: float = 5.0
    review_intent_llm_model: str | None = None
    review_intent_llm_base_url: str | None = None
    review_intent_fallback_mode: Literal[
        "contract_qa", "policy_compare", "scoped_check", "adhoc_test"
    ] = "policy_compare"
    review_intent_fail_closed: bool = True
    review_llm_retry_max: int = 2
    review_llm_retry_backoff_base_seconds: float = 2.0
    review_llm_retry_backoff_max_seconds: float = 8.0

    # Case 1 — ContractAgent (separate QA model from intent / review compare)
    contract_qa_llm_model: str | None = None
    contract_qa_llm_base_url: str | None = None
    contract_qa_llm_timeout_seconds: float = 30.0
    contract_qa_max_contract_chars: int = 80_000
    contract_qa_history_turns: int = 10
    contract_qa_history_max_chars: int = 8_000
    contract_qa_memory_max_chars: int = 2_000
    # Phase 2 — strict success (code default false; set true in prod/staging env)
    contract_qa_strict_success: bool = False
    review_strict_success_on_incomplete: bool = False

    # Case 3 — ScopedReviewAgent (optional; fall back to contract_qa / code defaults)
    scoped_check_llm_model: str | None = None
    scoped_check_llm_base_url: str | None = None
    scoped_check_llm_timeout_seconds: float | None = None
    scoped_check_max_contract_chars: int | None = None
    scoped_check_top_k: int = 8
    scoped_check_hit_text_chars: int = 4000
    scoped_check_hit_preview_chars: int = 800
    scoped_check_quote_query_chars: int = 300
    scoped_check_min_score_ratio: float = 0.5  # 0 disables relative filter
    scoped_check_min_score_abs: float = 0.05
    scoped_check_fts_fallback_enabled: bool = True
    scoped_check_history_turns: int = 5

    # V1 chat — persist uploaded contract on session matter and reuse on follow-ups
    # (no re-upload). Kill-switch: V1_SESSION_CONTRACT_REUSE_ENABLED=false
    v1_session_contract_reuse_enabled: bool = True
    # Cap persisted extract (align with Case 1 / Java Tika practical limits)
    v1_session_contract_max_chars: int = 80_000


@lru_cache
def get_settings() -> PlatformSettings:
    """Return cached platform settings."""
    return PlatformSettings()
