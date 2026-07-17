"""Centralized runtime configuration.

Single source of truth for tunable knobs (limits, thresholds, backend
selectors). Every value can be overridden via an environment variable, so
deployments adjust behavior without code changes. Modules read these instead of
hardcoding constants, which prevents drift and hardcoded-value bugs.

    from research_agent.config import config
    if len(messages) > config.COMPACT_THRESHOLD: ...

Note: dynamic filesystem paths (e.g. the per-session memory dir) are still
resolved at call time in ``memory_tools`` so they can change per request; only
stable numeric/selector knobs live here.
"""

from __future__ import annotations

import os
from pathlib import Path


def _load_platform_env() -> None:
    """Load ``legal_ai_platform/.env`` when this package is imported first.

    The platform gateway loads the same file from ``legal_ai_platform.__init__``,
    but research code is sometimes imported directly (tests, notebooks). Loading
    here is idempotent (``override=False``) and ensures fetch/supervisor knobs
  from ``.env`` are visible before ``config`` is constructed.
    """
    try:
        from dotenv import load_dotenv
    except ImportError:
        return

    repo_root = Path(__file__).resolve().parents[3]
    for env_path in (
        repo_root / "legal_ai_platform" / ".env",
        repo_root / "research_agent" / ".env",
    ):
        if env_path.is_file():
            load_dotenv(env_path, override=False)


_load_platform_env()


def _env(name: str, default: str) -> str:
    """Read an env var, treating empty/whitespace as unset."""
    value = os.environ.get(name)
    return value if value not in (None, "") else default


def _int(name: str, default: int) -> int:
    try:
        return int(_env(name, str(default)))
    except (TypeError, ValueError):
        return default


def _bool(name: str, default: bool) -> bool:
    value = _env(name, str(default).lower())
    return value.lower() in ("true", "1", "yes")


class _Config:
    """Process-wide configuration, populated from the environment at import."""

    def __init__(self) -> None:
        # ── Long-term memory index (MEMORY.md) size caps ─────────────────────
        self.MAX_ENTRYPOINT_LINES: int = _int("DEEP_RESEARCH_MEMORY_MAX_LINES", 200)
        self.MAX_ENTRYPOINT_BYTES: int = _int("DEEP_RESEARCH_MEMORY_MAX_BYTES", 25_000)

        # ── Conversation compaction (agent loops) ────────────────────────────
        self.COMPACT_THRESHOLD: int = _int("DEEP_RESEARCH_COMPACT_THRESHOLD", 12)
        self.KEEP_RECENT_MESSAGES: int = _int("DEEP_RESEARCH_KEEP_RECENT", 6)

        # ── Rolling per-session summary ──────────────────────────────────────
        self.SESSION_SUMMARY_THRESHOLD: int = _int("DEEP_RESEARCH_SESSION_SUMMARY_THRESHOLD", 12)
        self.SESSION_KEEP_RECENT: int = _int("DEEP_RESEARCH_SESSION_KEEP_RECENT", 6)

        # ── Supervisor / research loop limits ────────────────────────────────
        # 8 caps the supervisor loop's worst-case latency; raise via env for
        # exhaustive runs where response time is not a concern.
        self.MAX_RESEARCHER_ITERATIONS: int = _int("MAX_RESEARCHER_ITERATIONS", 8)
        self.MAX_CONCURRENT_RESEARCHERS: int = _int("MAX_CONCURRENT_RESEARCHERS", 3)

        # ── Report verification gate ─────────────────────────────────────────
        self.MAX_REVIEWER_RETRIES: int = _int("MAX_REVIEWER_RETRIES", 1)

        # ── Fetch discipline (researcher subgraph) ────────────────────────────
        # Ensures the memo has enough cited cases (SC + HC mix) before finishing.
        self.MIN_FETCHES: int = _int("MIN_FETCHES", 10)
        self.MIN_PRIMARY_FETCHES: int = _int("MIN_PRIMARY_FETCHES", 8)
        self.MIN_SEARCHES: int = _int("MIN_SEARCHES", 6)
        self.FETCH_MAX_CHARS: int = _int("FETCH_MAX_CHARS", 24000)
        # Each gate retry is a full researcher round; 3 keeps the fetch targets
        # while capping the worst-case stall (was 8).
        self.MAX_FETCH_GATE_RETRIES: int = _int("MAX_FETCH_GATE_RETRIES", 3)

        # ── Deterministic research bootstrap (pre-supervisor) ──────────────────
        self.ENABLE_RESEARCH_BOOTSTRAP: bool = _bool("ENABLE_RESEARCH_BOOTSTRAP", True)
        self.BOOTSTRAP_SEARCH_QUERIES: int = _int("BOOTSTRAP_SEARCH_QUERIES", 8)
        self.BOOTSTRAP_MAX_FETCHES: int = _int("BOOTSTRAP_MAX_FETCHES", 8)
        self.BOOTSTRAP_RESULTS_PER_QUERY: int = _int("BOOTSTRAP_RESULTS_PER_QUERY", 10)
        self.BOOTSTRAP_MIN_TARGET_FETCHES: int = _int("BOOTSTRAP_MIN_TARGET_FETCHES", 6)

        # ── Fast research (skip LLM supervisor when bootstrap has sources) ───
        self.FAST_RESEARCH_MODE: bool = _bool("FAST_RESEARCH_MODE", False)
        # Default matches bootstrap target so a successful bootstrap can skip
        # the supervisor without a separate FAST_MODE_MIN_FETCHES override.
        self.FAST_MODE_MIN_FETCHES: int = _int(
            "FAST_MODE_MIN_FETCHES",
            self.BOOTSTRAP_MIN_TARGET_FETCHES,
        )

        # ── Clarification gate (scoping phase) ─────────────────────────────────
        # When true (default), the LLM may ask ONE targeted follow-up question
        # before starting research to improve direction and result quality.
        self.ALLOW_CLARIFICATION: bool = _bool("ALLOW_CLARIFICATION", True)

        # ── infra Retrieval MCP server ────────────────────────────────────
        self.RETRIEVAL_SERVER_URL: str = _env("RETRIEVAL_SERVER_URL", "http://localhost:8001")
        # MCP legal-authority fan-out can run ~18s; keep client timeout above that.
        self.RETRIEVAL_TIMEOUT_SECONDS: float = max(
            45.0,
            float(_env("RETRIEVAL_TIMEOUT_SECONDS", "60")),
        )
        self.RETRIEVAL_MAX_RETRIES: int = _int("RETRIEVAL_MAX_RETRIES", 3)
        self.RETRIEVAL_MAX_CONCURRENCY: int = _int("RETRIEVAL_MAX_CONCURRENCY", 10)

        # ── Pluggable backends ───────────────────────────────────────────────
        self.MEMORY_BACKEND: str = _env("MEMORY_BACKEND", "file").lower()

        # ── Input validation ─────────────────────────────────────────────────
        # Hard cap on a single user message (chars) used to reject pathological
        # input before it reaches the LLM graph.
        self.MAX_INPUT_CHARS: int = _int("DEEP_RESEARCH_MAX_INPUT_CHARS", 100_000)

        # ── LLM context budgeting (mirrors LLM_* env vars in model_config) ───
        # Max chars of research findings passed to the memo writer before truncation.
        self.LLM_FINDINGS_CHAR_BUDGET: int = _int("LLM_FINDINGS_CHAR_BUDGET", 60_000)

        # ── Deep Research mode — exhaustive memo pipeline ───────────────────
        # Deep-only knobs (used by research_agent_full, supervisor, bootstrap).
        # Set DEEP_* env vars to override without affecting Normal Research mode.
        self.DEEP_LLM_FINDINGS_CHAR_BUDGET: int = _int(
            "DEEP_LLM_FINDINGS_CHAR_BUDGET", 100_000
        )
        self.DEEP_WRITER_MAX_TOKENS: int = _int("DEEP_WRITER_MAX_TOKENS", 16_384)
        self.DEEP_MIN_WRITER_COMPLETION_TOKENS: int = _int(
            "DEEP_MIN_WRITER_COMPLETION_TOKENS", 8192
        )
        self.DEEP_MAX_RESEARCHER_ITERATIONS: int = _int(
            "DEEP_MAX_RESEARCHER_ITERATIONS", self.MAX_RESEARCHER_ITERATIONS
        )
        self.DEEP_MIN_FETCHES: int = _int("DEEP_MIN_FETCHES", self.MIN_FETCHES)
        self.DEEP_MIN_PRIMARY_FETCHES: int = _int(
            "DEEP_MIN_PRIMARY_FETCHES", self.MIN_PRIMARY_FETCHES
        )
        self.DEEP_MIN_SEARCHES: int = _int("DEEP_MIN_SEARCHES", self.MIN_SEARCHES)
        self.DEEP_FETCH_MAX_CHARS: int = _int("DEEP_FETCH_MAX_CHARS", self.FETCH_MAX_CHARS)
        self.DEEP_BOOTSTRAP_SEARCH_QUERIES: int = _int(
            "DEEP_BOOTSTRAP_SEARCH_QUERIES", self.BOOTSTRAP_SEARCH_QUERIES
        )
        self.DEEP_BOOTSTRAP_MAX_FETCHES: int = _int(
            "DEEP_BOOTSTRAP_MAX_FETCHES", self.BOOTSTRAP_MAX_FETCHES
        )
        self.DEEP_BOOTSTRAP_RESULTS_PER_QUERY: int = _int(
            "DEEP_BOOTSTRAP_RESULTS_PER_QUERY", self.BOOTSTRAP_RESULTS_PER_QUERY
        )
        self.DEEP_BOOTSTRAP_MIN_TARGET_FETCHES: int = _int(
            "DEEP_BOOTSTRAP_MIN_TARGET_FETCHES", self.BOOTSTRAP_MIN_TARGET_FETCHES
        )
        # On by default: when the deterministic bootstrap already fetched enough
        # primary sources, the LLM supervisor loop is skipped entirely
        # (route_after_bootstrap) — the single largest latency saving.
        self.DEEP_FAST_RESEARCH_MODE: bool = _bool("DEEP_FAST_RESEARCH_MODE", True)

        # Re-fetch snippet-only sources and run targeted BNS/chargesheet searches
        self.ENABLE_SNIPPET_REFETCH: bool = _bool("ENABLE_SNIPPET_REFETCH", True)
        self.DEEP_SNIPPET_REFETCH_MAX: int = _int("DEEP_SNIPPET_REFETCH_MAX", 8)
        self.ENABLE_TARGETED_SOURCE_SUPPLEMENT: bool = _bool(
            "ENABLE_TARGETED_SOURCE_SUPPLEMENT", True
        )
        self.DEEP_SUPPLEMENT_MAX_QUERIES: int = _int("DEEP_SUPPLEMENT_MAX_QUERIES", 6)
        self.DEEP_SUPPLEMENT_MAX_FETCHES: int = _int("DEEP_SUPPLEMENT_MAX_FETCHES", 8)

        # Skip the LLM semantic verifier (use deterministic checks only).
        # Recommended on Mistral free tier to avoid extra API calls / 429 errors.
        self.LLM_SKIP_VERIFIER: bool = _bool("LLM_SKIP_VERIFIER", False)

        # ── Validation pipeline thresholds ───────────────────────────────────
        self.MIN_TRUST_SCORE: int = _int("MIN_TRUST_SCORE", 40)
        self.MIN_RELEVANCE_SCORE: int = _int("MIN_RELEVANCE_SCORE", 60)
        self.MIN_COVERAGE_SCORE: int = _int("MIN_COVERAGE_SCORE", 70)
        self.MAX_GAP_RESEARCH_ROUNDS: int = _int("MAX_GAP_RESEARCH_ROUNDS", 1)
        self.ENABLE_LLM_RELEVANCE_SCORING: bool = _bool("ENABLE_LLM_RELEVANCE_SCORING", False)
        self.ENABLE_SEMANTIC_CITATION_CHECK: bool = _bool("ENABLE_SEMANTIC_CITATION_CHECK", False)
        self.MIN_CITATION_COVERAGE_PCT: float = float(
            _env("MIN_CITATION_COVERAGE_PCT", "85")
        )
        self.VALIDATION_DOMAIN: str = _env("VALIDATION_DOMAIN", "legal").lower()

        # ── Normal Research mode (lightweight) ────────────────────────────────
        # Max search queries issued by the normal researcher loop (2-3 rounds).
        self.NORMAL_MAX_SEARCH_QUERIES: int = _int("NORMAL_MAX_SEARCH_QUERIES", 4)
        # Max document fetches in the normal researcher loop.
        self.NORMAL_MAX_FETCHES: int = _int("NORMAL_MAX_FETCHES", 6)
        # Concurrent full-text fetches in the normal researcher loop.
        self.NORMAL_FETCH_CONCURRENCY: int = _int("NORMAL_FETCH_CONCURRENCY", 4)
        # Results requested per search query in normal mode.
        self.NORMAL_RESULTS_PER_QUERY: int = _int("NORMAL_RESULTS_PER_QUERY", 6)
        # Max chars of retrieved text passed to the normal answer writer.
        self.NORMAL_FINDINGS_CHAR_BUDGET: int = _int("NORMAL_FINDINGS_CHAR_BUDGET", 12_000)
        # Max completion tokens for the normal answer writer (fallback when
        # retrieval mode is unknown; per-mode budgets below take precedence).
        self.NORMAL_ANSWER_MAX_TOKENS: int = _int("NORMAL_ANSWER_MAX_TOKENS", 2500)
        # Per-retrieval-mode completion budgets — raising these is the root-cause
        # fix for mid-sentence truncation on complex queries.
        self.NORMAL_MODE2_ANSWER_MAX_TOKENS: int = _int("NORMAL_MODE2_ANSWER_MAX_TOKENS", 2000)
        self.NORMAL_MODE3_ANSWER_MAX_TOKENS: int = _int("NORMAL_MODE3_ANSWER_MAX_TOKENS", 4500)
        # Minimum fetched (full-text) sources before the writer is invoked.
        # When fewer than this many sources are fetched, a "SOURCES INSUFFICIENT" message is returned.
        self.NORMAL_MIN_FETCHED_SOURCES: int = _int("NORMAL_MIN_FETCHED_SOURCES", 2)
        # MODE 2 targeted retrieval caps (normal pipeline).
        self.NORMAL_MODE2_MAX_SEARCH_QUERIES: int = _int("NORMAL_MODE2_MAX_SEARCH_QUERIES", 2)
        self.NORMAL_MODE2_MAX_FETCHES: int = _int("NORMAL_MODE2_MAX_FETCHES", 3)
        # MODE 1 direct-answer token budget.
        self.NORMAL_MODE1_ANSWER_MAX_TOKENS: int = _int("NORMAL_MODE1_ANSWER_MAX_TOKENS", 600)
        # MODE 2 bootstrap search cap (deep pipeline).
        self.DEEP_MODE2_BOOTSTRAP_SEARCH_QUERIES: int = _int("DEEP_MODE2_BOOTSTRAP_SEARCH_QUERIES", 2)
        # Run lightweight pre-LLM hallucination screening on research findings.
        self.ENABLE_EARLY_VERIFICATION: bool = _bool("ENABLE_EARLY_VERIFICATION", True)

        # Enable entity resolution (normalise case/statute names before research).
        self.ENABLE_ENTITY_RESOLUTION: bool = _bool("ENABLE_ENTITY_RESOLUTION", True)
        # Cap on the pre-research entity verification search — it runs on the
        # critical path, so a slow retrieval fan-out must not stall scoping.
        self.ENTITY_VERIFICATION_TIMEOUT_SECONDS: float = float(
            _env("ENTITY_VERIFICATION_TIMEOUT_SECONDS", "8")
        )
        # Optional path to a static entity knowledge-base JSON file.
        self.ENTITY_KB_PATH: str = _env("ENTITY_KB_PATH", "")

        # ── Temporal law selector (IPC/CrPC → BNS/BNSS/BSA transition) ─────────
        self.ENABLE_TEMPORAL_LAW: bool = _bool("ENABLE_TEMPORAL_LAW", True)

        # ── Research-type classification (deep vs normal routing) ───────────────
        self.ENABLE_RESEARCH_TYPE_CLASSIFICATION: bool = _bool(
            "ENABLE_RESEARCH_TYPE_CLASSIFICATION", False
        )

        # ── Query routing (statute fast-path, jurisdictional routing) ───────────
        # On by default so simple tiers (statute lookup, definition) get the
        # "fast" writer role instead of the heavyweight reasoning model.
        self.ENABLE_QUERY_ROUTING: bool = _bool("ENABLE_QUERY_ROUTING", True)
        self.ENABLE_STATUTE_FAST_PATH: bool = _bool("ENABLE_STATUTE_FAST_PATH", False)
        # ── Citation path — deterministic bare-act lookup queries when the user
        # cites a specific provision (e.g. "Section 138 NI Act", "Article 21").
        self.ENABLE_CITATION_PATH: bool = _bool("ENABLE_CITATION_PATH", True)

        # ── Retrieval recovery (retry degraded MCP results) ──────────────────────
        self.MAX_RETRIEVAL_RECOVERY_ROUNDS: int = _int("MAX_RETRIEVAL_RECOVERY_ROUNDS", 2)

        # ── Retrieval result cache ───────────────────────────────────────────────
        self.ENABLE_RETRIEVAL_CACHE: bool = _bool("ENABLE_RETRIEVAL_CACHE", True)
        # Statute text and decided cases are effectively immutable — long TTLs
        # make repeat queries hit the cache instead of the retrieval server.
        self.RETRIEVAL_CACHE_TTL_STATUTE: int = _int("RETRIEVAL_CACHE_TTL_STATUTE", 604_800)
        self.RETRIEVAL_CACHE_TTL_CASE: int = _int("RETRIEVAL_CACHE_TTL_CASE", 86_400)
        self.RETRIEVAL_CACHE_TTL_QUERY: int = _int("RETRIEVAL_CACHE_TTL_QUERY", 1_800)

        # ── Validation pipeline feature flags ────────────────────────────────────
        self.ENABLE_CONTAMINATION_GUARD: bool = _bool("ENABLE_CONTAMINATION_GUARD", True)
        self.USE_AUTHORITY_HIERARCHY_RANKING: bool = _bool(
            "USE_AUTHORITY_HIERARCHY_RANKING", True
        )

        # ── Deep research tail-completion pass ───────────────────────────────────
        # A second, faster model pass that fills in missing sections.
        self.DEEP_TAIL_COMPLETION_ENABLED: bool = _bool("DEEP_TAIL_COMPLETION_ENABLED", True)
        self.DEEP_TAIL_MODEL_ROLE: str = _env("DEEP_TAIL_MODEL_ROLE", "fast")
        self.DEEP_TAIL_MAX_TOKENS: int = _int("DEEP_TAIL_MAX_TOKENS", 4_096)
        # Max chars of findings passed to the deep report writer (pre-compression).
        self.DEEP_WRITER_FINDINGS_CHAR_BUDGET: int = _int(
            "DEEP_WRITER_FINDINGS_CHAR_BUDGET", 100_000
        )

        if self.FAST_RESEARCH_MODE:
            # Cap only unset knobs — explicit MIN_FETCHES in .env is always honored.
            if os.environ.get("MIN_FETCHES") is None:
                self.MIN_FETCHES = min(self.MIN_FETCHES, 4)
            if os.environ.get("MIN_PRIMARY_FETCHES") is None:
                self.MIN_PRIMARY_FETCHES = min(self.MIN_PRIMARY_FETCHES, 2)
            if os.environ.get("MIN_SEARCHES") is None:
                self.MIN_SEARCHES = min(self.MIN_SEARCHES, 4)
            if os.environ.get("MAX_FETCH_GATE_RETRIES") is None:
                self.MAX_FETCH_GATE_RETRIES = min(self.MAX_FETCH_GATE_RETRIES, 3)


config = _Config()
