"""Review agent runtime configuration — section-first production pipeline."""

from __future__ import annotations

import contextvars
import logging
import os
import time
from pathlib import Path
from typing import Any, Literal

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_ENV_FILE = Path(__file__).resolve().parent.parent / ".env"

logger = logging.getLogger(__name__)
_config_cap_warned = False
_routing_allowlist_warned = False


class ReviewSettings(BaseSettings):
    """Settings for section-first compliance review."""

    model_config = SettingsConfigDict(
        env_file=str(_ENV_FILE),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    compliance_llm_temperature: float = 0.0
    # contract_routing.py only — pipeline retries live in llm_gateway.invoke_structured
    compliance_llm_max_retries: int = 1
    compliance_llm_role: str = "reasoning"
    compliance_llm_max_tokens: int = 2048

    llm_global_concurrency: int = 2
    llm_rate_limit_max_retries: int = 3
    llm_rate_limit_backoff_base_seconds: float = 2.0
    llm_rate_limit_backoff_max_seconds: float = 30.0
    llm_rate_limit_profile: Literal["default", "mistral_conservative"] = "default"
    llm_review_posture_enabled: bool = True
    # Phase B-RC — review-scoped quota counters and HOT pacing (no batch size change)
    llm_review_scope_reset_events: bool = True
    llm_hot_structure_split_max: int = 12
    llm_hot_acquire_pause_enabled: bool = True
    llm_hot_acquire_pause_max_seconds: float = 1.5
    # TEMP Phase B — remove with review_agent/models/llm_key_pool.py
    llm_key_pool_enabled: bool = False
    llm_api_keys: str = ""

    review_min_section_chars: int = 40

    review_policy_scope: Literal["indexed", "request"] = "indexed"
    contract_routing_mode: Literal["llm", "lexical"] = "llm"
    contract_routing_max_chars: int = 12_000
    review_plan_llm_max_tokens: int = 1024
    # 0 = no flat cap after grouping; group cap only (discovery_max_policy_groups*)
    discovery_max_policies: int = 0
    discovery_group_mode: Literal["category", "flat"] = "category"
    discovery_group_cap_mode: Literal["fixed", "adaptive"] = "adaptive"
    discovery_max_policy_groups: int = 6
    discovery_min_policy_groups: int = 6
    discovery_max_policy_groups_ceiling: int = 20
    discovery_topic_cap_mode: Literal["fixed", "adaptive"] = "adaptive"
    discovery_max_topics: int = 8
    discovery_max_topics_ceiling: int = 20
    discovery_top_k_per_topic: int = 5
    discovery_min_score: float = 0.08
    discovery_contract_type_filter: bool = True
    discovery_contract_type_fallback_min_hits: int = 4
    discovery_section_category_sweep: bool = True
    discovery_category_reserve_slots: bool = True
    discovery_category_score_boost: float = 0.15
    discovery_vendor_complete_threshold: int = 10

    section_classify_batch_size: int = 4
    section_classify_batch_size_on_parse_fail: int = 2
    section_classify_max_chars: int = 12_000
    section_classify_mode: Literal["lexical_first", "llm_only"] = "lexical_first"
    section_classify_batch_retry_single: bool = True
    section_lexical_body_scan_chars: int = 800
    section_lexical_full_body_max_chars: int = 4000
    section_classify_block_general_substantive: bool = True
    section_cross_ref_enabled: bool = True
    section_compare_context_max_chars: int = 3000
    gap_boilerplate_skip_compare: bool = True
    retrieval_recall_top_k: int = 30
    retrieval_final_top_k: int = 12
    retrieval_max_attempts: int = 3
    retrieval_broaden_on_retry: bool = True
    retrieval_category_hard_filter: bool = True
    # SR-01 — meaning-first recall inside scoped policies (tag-second precision)
    retrieval_meaning_first_enabled: bool = False
    retrieval_section_query_max_chars: int = 2000
    retrieval_category_filter_fallback: bool = False
    retrieval_scope_fallback_on_category_miss: bool = True
    retrieval_penalize_preamble_general: bool = True
    retrieval_skip_hard_filter_for_general: bool = True
    retrieval_max_hits_per_document: int = 3
    named_policy_routing_enabled: bool = True
    retrieval_relevance_gate_enabled: bool = True
    retrieval_relevance_min_score: float = 0.2
    retrieval_relevance_keep_best_fallback: bool = False
    policy_coverage_enabled: bool = True
    policy_coverage_min_score: float = 0.34
    policy_coverage_require_specific_overlap: bool = True
    retrieval_coverage_filter_aligned: bool = True
    incorporation_guard_enabled: bool = True
    topic_mismatch_guard_enabled: bool = True
    equivalence_guard_enabled: bool = True
    finding_dedupe_topic_cluster: bool = True
    retrieval_category_min_overlap: int = 0
    discovery_warn_on_cap: bool = True
    section_compare_batch_size: int = 8
    section_compare_max_findings_per_section: int = 4
    finding_dedupe_across_policies: bool = True
    section_compare_max_tokens: int = 48_000
    section_compare_max_section_chars: int = 32_000
    section_retrieval_concurrency: int = 8
    section_compare_concurrency: int = 2
    obligation_compare_concurrency: int = 2
    compare_policy_hit_mode: Literal["all_top_k", "category_aligned", "primary_only"] = "category_aligned"
    compare_max_policy_hits: int = 3
    compare_hit_min_relevance_score: float = 0.35
    compare_hit_allow_primary_fallback: bool = False
    compare_hit_trust_retrieval_gate: bool = True
    compare_batch_retry_single: bool = True
    compare_rate_limit_retry_enabled: bool = True
    compare_rate_limit_retry_delay_seconds: float = 8.0
    compare_rate_limit_retry_max_per_section: int = 1
    compare_deferred_retry_enabled: bool = True
    compare_deferred_retry_delay_seconds: float = 12.0
    compare_deferred_retry_max_sections: int = 12
    compare_deferred_retry_rate_limited_only: bool = True
    compare_deferred_retry_backoff_multiplier: float = 1.5
    section_compare_inter_batch_delay_seconds: float = 0.0
    compare_failure_transient_inconclusive: bool = True
    compare_quote_anchor_enabled: bool = True
    compare_token_budget_mode: Literal["aligned", "legacy"] = "aligned"
    compare_token_pack_mode: Literal["first_fit", "best_fit"] = "best_fit"
    playbook_compare_max_chars: int = 2000

    final_gap_verify_enabled: bool = True
    final_gap_recall_top_k: int = 30
    final_verify_unclear_recompare_enabled: bool = True
    final_verify_unclear_recompare_max_sections: int = 8
    final_verify_unclear_recompare_cap_mode: Literal["fixed", "adaptive"] = "adaptive"
    final_verify_coverage_gate_recompare_enabled: bool = True

    config_advisory_enabled: bool = True

    gap_status_substantive_inconclusive: bool = True
    gap_upgrade_after_gap_llm: bool = True

    enforce_section_coverage: bool = True
    review_preflight_enabled: bool = True
    review_preflight_mcp_capability_probe: bool = True
    review_log_json: bool = False
    review_metrics_enabled: bool = False

    document_mcp_timeout_seconds: float = 60.0
    document_mcp_health_timeout_seconds: float = 5.0
    document_mcp_ingest_timeout_seconds: float = 120.0
    document_mcp_search_timeout_seconds: float = 30.0

    # PF-1D — MCP search cache + HTTP pool (Tier 4)
    mcp_search_cache_enabled: bool = True
    mcp_http_max_keepalive_connections: int = 40
    mcp_http_max_connections: int = 100
    # MCP global in-flight cap (mirrors llm_global_concurrency; process-wide singleton)
    mcp_global_concurrency: int = 6
    mcp_circuit_breaker_failure_threshold: int = 10
    mcp_circuit_breaker_reset_seconds: float = 60.0
    mcp_semaphore_acquire_timeout_seconds: float = 60.0
    mcp_semaphore_acquire_warn_seconds: float = 30.0

    playbook_enrich_compare: bool = True
    playbook_load_registry: bool = False
    grounding_downgrade_not_drop: bool = True
    grounding_rerun_coverage: bool = True
    grounding_relax_compliant_empty_policy: bool = False
    grounding_skip_compare_validated_quotes: bool = True
    grounding_quote_repair_before_keep_flag: bool = True
    # R6 F3: empty-quote IPC grounded=False (Slice-2 ON).
    # Kill-switch: set False / GROUNDING_IPC_MARK_UNGROUNDED=false (Slice-1 behavior).
    grounding_ipc_mark_ungrounded: bool = True
    # R10 F3: hit-local section canonicalize at compare (retrieval hits only).
    grounding_section_resolve_compare_enabled: bool = True
    # R10 F3 Slice-2: store-local resolve-on-empty at grounding (list_sections).
    # Kill-switch: False / GROUNDING_SECTION_RESOLVE_GROUND_ENABLED=false.
    grounding_section_resolve_ground_enabled: bool = False
    conflict_emit_on_skip: bool = False

    engine_diagnosis_enabled: bool = True
    # Phase G — optional baseline profile for funnel interpretation (empty = off)
    baseline_profile: str = ""

    # PF-1C / PG-7 — serial default for production; parallel_hybrid for pilot tenants
    review_pipeline_mode: Literal["serial", "parallel_hybrid"] = "serial"
    runtime_auto_serial_section_threshold: int = 12
    runtime_large_contract_obligation_cap_sections: int = 15
    runtime_large_contract_obligation_cap: int = 80
    review_pipeline_tenant_allowlist: str = ""
    obligation_retrieval_skip_resolved_sections: bool = True
    # OB-01 — when parallel_hybrid, do not skip obligations on pre-compare section hits alone
    obligation_skip_resolved_parallel_guard: bool = True
    obligation_retrieval_section_hit_reuse: bool = True

    compare_branch_fail_open: bool = True
    grounding_branch_fail_open: bool = True

    artifact_include_hit_refs: bool = True
    artifact_max_hit_refs_per_section: int = 10
    report_llm_summary: bool = False
    report_llm_summary_max_tokens: int = 256
    review_emit_trust_flags: bool = True

    # Phase 2 — wall-clock cap on graph.ainvoke (0 = disable)
    review_agent_timeout_seconds: float = 600.0
    review_agent_timeout_max_seconds: float = 3600.0
    review_timeout_by_tenant_json: str = ""

    obligation_routing_enabled: bool = False
    obligation_extract_enabled: bool = True
    obligation_extract_batch_size: int = 6
    obligation_extract_batch_retry_single: bool = True
    obligation_extract_max_section_chars: int = 8000
    # IPC7-EX1 — ensure every reviewable section has ≥1 obligation when LLM omits sections
    obligation_extract_backfill_missing_sections: bool = True

    semantic_planner_enabled: bool = True
    semantic_planner_batch_size: int = 10
    semantic_planner_max_obligation_chars: int = 1500
    routing_alias_min_score: float = 0.92
    routing_alias_token_fallback_enabled: bool = True
    routing_compare_min_confidence: float = 0.75
    routing_ipc_max_confidence: float = 0.60
    obligation_compare_min_routing_confidence: float = 0.35
    # PR-01 / PR-06 — floor planner confidence when obligation cites a named policy
    routing_planner_explicit_mention_confidence_floor: float = 0.55

    catalog_match_top_k: int = 12
    catalog_match_max_candidates: int = 8
    catalog_match_min_score: float = 0.25
    catalog_match_obligation_fallback_enabled: bool = True
    catalog_match_title_min_score: float = 0.15
    catalog_match_max_queries: int = 4
    # PR-05B / IPC4 — run catalog search even when planner confidence < routing_ipc_max_confidence
    catalog_match_search_on_low_confidence: bool = True
    ipc3_catalog_marginal_compare_enabled: bool = False
    ipc3_catalog_marginal_min_score: float = 0.22
    routing_discovery_before_match: bool = True
    # IPC4 — deterministic catalog recovery when semantic search returns zero candidates
    catalog_match_taxonomy_recovery_enabled: bool = True
    catalog_match_taxonomy_recovery_min_score: float = 0.08
    catalog_match_taxonomy_recovery_max_candidates: int = 3
    catalog_match_broad_fence_min_confidence: float = 0.65
    catalog_match_broad_fence_min_score: float = 0.05

    obligation_retrieval_enabled: bool = True
    obligation_retrieval_concurrency: int = 4
    obligation_retrieval_max_queries: int = 4
    obligation_retrieval_union_top_k: int = 20
    obligation_retrieval_keep_best_fallback: bool = True
    obligation_retrieval_adaptive_ladder: bool = True
    obligation_retrieval_parallel_queries: bool = True
    obligation_retrieval_weak_expand_probe_only: bool = False
    obligation_relevance_use_lexical_categories: bool = True
    obligation_relevance_fallback_on_overlap_miss: bool = True

    evidence_sufficiency_enabled: bool = True
    evidence_min_hits: int = 1
    evidence_min_score: float = 0.35
    evidence_min_concept_overlap: float = 0.15
    evidence_min_doc_coverage: float = 0.0
    evidence_expand_max_rounds: int = 2
    evidence_expand_broaden_mode: Literal["concepts", "catalog_neighbor", "both"] = "both"
    evidence_expand_max_extra_docs: int = 3
    evidence_expand_concurrency: int = 4
    # PR-01 — defer lexical veto to compare LLM when rerank score is strong
    evidence_rerank_bypass_enabled: bool = True
    evidence_rerank_bypass_min_confidence: float = 0.55
    # When catalog match returns candidates, retrieve + gate on hits instead of hard IPC.
    evidence_compare_on_catalog_candidates: bool = True

    obligation_compare_enabled: bool = True
    obligation_compare_batch_size: int = 24
    obligation_compare_max_tokens: int = 48_000
    obligation_compare_max_obligation_chars: int = 3000
    # IPC0-R — v2 prompt gated until E-LLM1 experiment
    obligation_compare_prompt_v2_enabled: bool = False
    # IPC3 E-BP2 — boilerplate substantive override (default off)
    ipc3_boilerplate_substantive_override_enabled: bool = False
    # IPC3 E-EV1 — semantic overlap gate (default off; calibrate before enable)
    evidence_semantic_overlap_enabled: bool = False
    evidence_min_semantic_overlap: float = 0.72
    # IPC3 — defer low_routing_confidence IPC when rerank + catalog candidates are strong
    evidence_low_routing_rerank_defer_enabled: bool = True
    # IPC6-EV1 — after expand exhausted, marginal hits defer to compare LLM
    evidence_expand_exhausted_defer_enabled: bool = True
    evidence_expand_exhausted_min_score_ratio: float = 0.85
    # IPC4 — catalog fenced strong + retrieval hits → compare (planner confidence not required)
    evidence_catalog_strong_defer_enabled: bool = True
    obligation_section_cutover_mode: Literal["skip", "legacy_parallel", "ipc_fallback"] = "ipc_fallback"

    routing_cache_enabled: bool = True
    routing_cache_ttl_seconds: int = 300
    routing_plan_cache_max_entries: int = 500
    max_obligations_per_review: int = 200
    max_obligations_per_section: int = 8
    obligations_summary_enabled: bool = True
    obligations_summary_max_items: int = 50
    obligations_summary_max_text_chars: int = 500
    counsel_highlights_enabled: bool = True
    counsel_highlights_max_items: int = 15
    counsel_highlights_max_obligation_inputs: int = 40
    counsel_highlights_max_tokens: int = 2048
    counsel_highlights_parse_retry: bool = True
    obligation_cap_mode: Literal["round_robin", "sequential"] = "round_robin"
    max_planner_calls_per_review: int = 60
    max_catalog_search_calls_per_review: int = 300
    routing_planner_max_catalog_policies: int = 12
    obligation_routing_tenant_allowlist: str = ""
    obligation_routing_tenant_denylist: str = ""

    recovery_promote_obligation_ipc_gaps: bool = True

    guard_pass_enabled: bool = True
    guard_pass_mode: Literal["llm"] = "llm"
    guard_pass_concurrency: int = 2
    guard_pass_batch_size: int = 8
    guard_pass_non_compliant_only: bool = True
    guard_pass_grounded_compliant_enabled: bool = True
    guard_pass_max_tokens: int = 512
    guard_rationale_repair_enabled: bool = True
    guard_rationale_repair_batch_enabled: bool = True

    quote_repair_enabled: bool = True
    quote_repair_batch_enabled: bool = True
    quote_repair_batch_size: int = 6
    quote_repair_max_chars: int = 8_000
    quote_repair_max_tokens: int = 512
    grounding_downgrade_mode: Literal["inconclusive", "keep_status_flag"] = "inconclusive"
    # Phase VT — verdict trust (production: no COMPLIANT without policy quote)
    verdict_trust_gates_enabled: bool = True
    verdict_require_policy_quote_for_compliant: bool = True
    verdict_require_policy_quote_for_non_compliant: bool = True
    verdict_min_policy_quote_chars: int = 12
    verdict_cap_confidence_by_routing: bool = True
    verdict_downgrade_ungrounded_verdicts: bool = True

    @model_validator(mode="before")
    @classmethod
    def _migrate_section_classify_settings(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        if "section_classify_lexical_fallback" in data and "section_classify_mode" not in data:
            if data["section_classify_lexical_fallback"] is False:
                data["section_classify_mode"] = "llm_only"
        return data


def _maybe_warn_discovery_cap(settings: ReviewSettings) -> None:
    global _config_cap_warned
    if _config_cap_warned:
        return
    _config_cap_warned = True
    if settings.discovery_max_policies > 0 and settings.discovery_group_cap_mode == "adaptive":
        logger.info(
            "discovery_max_policies=%s applies flat cap after group cap; "
            "enterprise deploys typically use 0",
            settings.discovery_max_policies,
        )


def _maybe_warn_obligation_routing_allowlist(settings: ReviewSettings) -> None:
    global _routing_allowlist_warned
    if _routing_allowlist_warned:
        return
    if not settings.obligation_routing_enabled:
        return
    if settings.obligation_routing_tenant_allowlist.strip():
        return
    _routing_allowlist_warned = True
    logger.warning(
        "OBLIGATION_ROUTING_ENABLED=true with empty OBLIGATION_ROUTING_TENANT_ALLOWLIST — "
        "hybrid routing runs for all tenants (advisory E2)"
    )


def _apply_rate_limit_profile(settings: ReviewSettings) -> ReviewSettings:
    """Optional Mistral-safe defaults; explicit env vars always win."""
    if settings.llm_rate_limit_profile != "mistral_conservative":
        return settings
    updates: dict[str, int | float] = {}
    if "LLM_GLOBAL_CONCURRENCY" not in os.environ:
        updates["llm_global_concurrency"] = 1
    if "LLM_RATE_LIMIT_MAX_RETRIES" not in os.environ:
        updates["llm_rate_limit_max_retries"] = 5
    if "LLM_RATE_LIMIT_BACKOFF_MAX_SECONDS" not in os.environ:
        updates["llm_rate_limit_backoff_max_seconds"] = 60.0
    if "LLM_HOT_ACQUIRE_PAUSE_MAX_SECONDS" not in os.environ:
        updates["llm_hot_acquire_pause_max_seconds"] = 10.0
    if "SECTION_COMPARE_CONCURRENCY" not in os.environ:
        updates["section_compare_concurrency"] = 1
    if "OBLIGATION_COMPARE_CONCURRENCY" not in os.environ:
        updates["obligation_compare_concurrency"] = 1
    if "SECTION_COMPARE_BATCH_SIZE" not in os.environ:
        updates["section_compare_batch_size"] = 4
    if "OBLIGATION_COMPARE_BATCH_SIZE" not in os.environ:
        updates["obligation_compare_batch_size"] = 12
    if "COMPARE_RATE_LIMIT_RETRY_DELAY_SECONDS" not in os.environ:
        updates["compare_rate_limit_retry_delay_seconds"] = 15.0
    if "COMPARE_DEFERRED_RETRY_DELAY_SECONDS" not in os.environ:
        updates["compare_deferred_retry_delay_seconds"] = 20.0
    if not updates:
        return settings
    return settings.model_copy(update=updates)


def build_runtime_settings_snapshot(
    review: ReviewSettings | None = None,
    core: Any | None = None,
) -> dict[str, str | int | float | bool]:
    """Non-secret resolved settings for ops reproducibility."""
    resolved = review or ReviewSettings()
    if core is None:
        from document_core.config import get_settings as get_core_settings

        core = get_core_settings()

    reranker_backend = core.reranker_backend if core.reranker_enabled else "off"
    return {
        "review_policy_scope": resolved.review_policy_scope,
        "discovery_group_mode": resolved.discovery_group_mode,
        "discovery_group_cap_mode": resolved.discovery_group_cap_mode,
        "discovery_max_policy_groups": resolved.discovery_max_policy_groups,
        "discovery_min_policy_groups": resolved.discovery_min_policy_groups,
        "discovery_max_policy_groups_ceiling": resolved.discovery_max_policy_groups_ceiling,
        "discovery_max_policies": resolved.discovery_max_policies,
        "discovery_max_topics_ceiling": resolved.discovery_max_topics_ceiling,
        "discovery_vendor_complete_threshold": resolved.discovery_vendor_complete_threshold,
        "section_classify_mode": resolved.section_classify_mode,
        "compare_policy_hit_mode": resolved.compare_policy_hit_mode,
        "compare_max_policy_hits": resolved.compare_max_policy_hits,
        "guard_pass_enabled": resolved.guard_pass_enabled,
        "guard_pass_batch_size": resolved.guard_pass_batch_size,
        "quote_repair_batch_enabled": resolved.quote_repair_batch_enabled,
        "quote_repair_batch_size": resolved.quote_repair_batch_size,
        "guard_rationale_repair_batch_enabled": resolved.guard_rationale_repair_batch_enabled,
        "llm_global_concurrency": resolved.llm_global_concurrency,
        "llm_rate_limit_max_retries": resolved.llm_rate_limit_max_retries,
        "llm_rate_limit_profile": resolved.llm_rate_limit_profile,
        "llm_review_posture_enabled": resolved.llm_review_posture_enabled,
        "llm_review_scope_reset_events": resolved.llm_review_scope_reset_events,
        "llm_hot_structure_split_max": resolved.llm_hot_structure_split_max,
        "llm_hot_acquire_pause_enabled": resolved.llm_hot_acquire_pause_enabled,
        "review_pipeline_mode": resolved.review_pipeline_mode,
        "compare_branch_fail_open": resolved.compare_branch_fail_open,
        "grounding_branch_fail_open": resolved.grounding_branch_fail_open,
        "obligation_section_cutover_mode": resolved.obligation_section_cutover_mode,
        "obligation_retrieval_skip_resolved_sections": resolved.obligation_retrieval_skip_resolved_sections,
        "obligation_skip_resolved_parallel_guard": resolved.obligation_skip_resolved_parallel_guard,
        "obligation_retrieval_section_hit_reuse": resolved.obligation_retrieval_section_hit_reuse,
        "mcp_search_cache_enabled": resolved.mcp_search_cache_enabled,
        "mcp_http_max_connections": resolved.mcp_http_max_connections,
        "mcp_global_concurrency": resolved.mcp_global_concurrency,
        "mcp_semaphore_acquire_timeout_seconds": resolved.mcp_semaphore_acquire_timeout_seconds,
        "mcp_semaphore_acquire_warn_seconds": resolved.mcp_semaphore_acquire_warn_seconds,
        "section_compare_batch_size": resolved.section_compare_batch_size,
        "section_compare_inter_batch_delay_seconds": (
            resolved.section_compare_inter_batch_delay_seconds
        ),
        "compare_token_budget_mode": resolved.compare_token_budget_mode,
        "compare_token_pack_mode": resolved.compare_token_pack_mode,
        "playbook_compare_max_chars": resolved.playbook_compare_max_chars,
        "config_advisory_enabled": resolved.config_advisory_enabled,
        "final_verify_unclear_recompare_cap_mode": resolved.final_verify_unclear_recompare_cap_mode,
        "obligation_routing_enabled": resolved.obligation_routing_enabled,
        "obligation_routing_tenant_allowlist": resolved.obligation_routing_tenant_allowlist,
        "review_pipeline_tenant_allowlist": resolved.review_pipeline_tenant_allowlist,
        "compare_quote_anchor_enabled": resolved.compare_quote_anchor_enabled,
        "guard_pass_non_compliant_only": resolved.guard_pass_non_compliant_only,
        "policy_coverage_enabled": resolved.policy_coverage_enabled,
        "final_verify_unclear_recompare_enabled": resolved.final_verify_unclear_recompare_enabled,
        "final_verify_coverage_gate_recompare_enabled": (
            resolved.final_verify_coverage_gate_recompare_enabled
        ),
        "baseline_profile": resolved.baseline_profile or "",
        "routing_alias_min_score": resolved.routing_alias_min_score,
        "evidence_min_score": resolved.evidence_min_score,
        "evidence_min_concept_overlap": resolved.evidence_min_concept_overlap,
        "evidence_rerank_bypass_enabled": resolved.evidence_rerank_bypass_enabled,
        "catalog_match_max_candidates": resolved.catalog_match_max_candidates,
        "obligation_retrieval_union_top_k": resolved.obligation_retrieval_union_top_k,
        "routing_discovery_before_match": resolved.routing_discovery_before_match,
        "recovery_promote_obligation_ipc_gaps": resolved.recovery_promote_obligation_ipc_gaps,
        "retrieval_final_top_k": resolved.retrieval_final_top_k,
        "retrieval_category_hard_filter": resolved.retrieval_category_hard_filter,
        "retrieval_meaning_first_enabled": resolved.retrieval_meaning_first_enabled,
        "retrieval_section_query_max_chars": resolved.retrieval_section_query_max_chars,
        "compare_hit_allow_primary_fallback": resolved.compare_hit_allow_primary_fallback,
        "reranker_enabled": core.reranker_enabled,
        "reranker_backend": reranker_backend,
    }


_settings_cache: ReviewSettings | None = None
_settings_cached_at: float = 0.0
# ContextVar, not a module global: run_review() is invoked concurrently (one
# call per in-flight review), and each call's settings snapshot must only be
# visible to its own async call chain. A plain global here previously meant
# two concurrent reviews would read/overwrite each other's settings.
_runtime_review_override: contextvars.ContextVar[ReviewSettings | None] = contextvars.ContextVar(
    "runtime_review_override", default=None
)
_SETTINGS_TTL = float(os.getenv("SETTINGS_CACHE_TTL_SECONDS", "30"))


def set_runtime_review_override(settings: ReviewSettings | None) -> contextvars.Token:
    """Per-review settings snapshot (PCOV-1). Reset via the returned token in run_review's finally."""
    return _runtime_review_override.set(settings)


def reset_runtime_review_override(token: contextvars.Token) -> None:
    """Undo set_runtime_review_override — restores the prior context value, not just None."""
    _runtime_review_override.reset(token)


def get_settings() -> ReviewSettings:
    global _settings_cache, _settings_cached_at
    override = _runtime_review_override.get()
    if override is not None:
        return override
    now = time.monotonic()
    if _settings_cache is not None and (now - _settings_cached_at) < _SETTINGS_TTL:
        return _settings_cache
    settings = _apply_rate_limit_profile(ReviewSettings())
    _maybe_warn_discovery_cap(settings)
    _maybe_warn_obligation_routing_allowlist(settings)
    _settings_cache = settings
    _settings_cached_at = now
    return settings


def _clear_settings_cache() -> None:
    global _settings_cache, _settings_cached_at
    _settings_cache = None
    _settings_cached_at = 0.0


get_settings.cache_clear = _clear_settings_cache  # type: ignore[attr-defined]
