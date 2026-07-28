"""Review agent runtime configuration — section-first production pipeline."""

from __future__ import annotations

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
    # A2 / Class C — soft-type allowlist compare (DA-1/DA-7).
    # Full-4 gate PASS 2026-07-20 (cite=2, NC=4, incomplete=N) → default ON.
    # Kill-switch: GAP_BOILERPLATE_SOFT_TYPE_ALLOWLIST_COMPARE=false
    gap_boilerplate_soft_type_allowlist_compare: bool = True
    # Comma-separated normalized type tokens (not exact titles).
    gap_boilerplate_soft_compare_types: str = "entire_agreement,assignment,notices"
    # When soft allowlist ON: incompatible-only hits → IPC fail-closed (DA-10).
    gap_boilerplate_force_compare_compatible_hits_only: bool = True
    retrieval_recall_top_k: int = 30
    retrieval_final_top_k: int = 12
    retrieval_max_attempts: int = 3
    retrieval_broaden_on_retry: bool = True
    # FTS-1 — pilot only: skip FTS when dense+category first pass is already sufficient.
    # Strict tenant allowlist; empty allowlist keeps the optimization inactive.
    retrieval_skip_fts_when_dense_meta_ok: bool = False
    retrieval_skip_fts_tenant_allowlist: str = ""
    # FTS-2 — compact keyword query for FTS path only (default OFF = full meaning-first query).
    # Pair with document_core FTS_QUERY_MODE=or_terms|websearch for recall; kill-switch = false.
    retrieval_fts_compact_query_enabled: bool = False
    retrieval_fts_compact_query_max_terms: int = 12
    retrieval_category_hard_filter: bool = True
    # Phase A A3 — recall-only query-time expansion; default OFF (strict categories unchanged).
    retrieval_use_categories_expanded: bool = False
    # SR-01 — meaning-first recall inside scoped policies (tag-second precision)
    retrieval_meaning_first_enabled: bool = False
    retrieval_section_query_max_chars: int = 2000
    # Phase B1 — compact concept query; default OFF (no prod behavior change).
    retrieval_compact_concept_query_enabled: bool = False
    retrieval_compact_concept_query_max_chars: int = 300
    # Phase B1b — when meaning-first ON, keep hard filter if True; default False preserves coupling.
    retrieval_meaning_first_keeps_category_filter: bool = False
    # Phase B3 — per-attempt fusion override; default OFF.
    retrieval_dynamic_fusion_enabled: bool = False
    retrieval_fusion_named_policy_weight: float = 0.20
    retrieval_fusion_title_heavy_weight: float = 0.15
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
    # C1 — quote topic vs finding label (default ON after C1+C2 full-4 PASS 2026-07-20)
    # Kill-switch: COMPARE_QUOTE_LABEL_TOPIC_GUARD_ENABLED=false
    compare_quote_label_topic_guard_enabled: bool = True
    compare_quote_label_topic_counter_only: bool = False
    # C1-extend — also run detector on findings at grounding entry (covers section_first_final)
    compare_quote_label_topic_guard_on_findings: bool = True
    # C2 redesign — strip allowlisted sources to IPC-no-cite after guard fail
    # Kill-switch: GUARD_FAIL_CITE_STRIP_ENABLED=false
    guard_fail_cite_strip_enabled: bool = True
    guard_fail_cite_strip_sources: str = "playbook_compare,obligation_compare"
    equivalence_guard_enabled: bool = True
    finding_dedupe_topic_cluster: bool = True
    retrieval_category_min_overlap: int = 0
    discovery_warn_on_cap: bool = True
    section_compare_batch_size: int = 8
    section_compare_max_findings_per_section: int = 4
    finding_dedupe_across_policies: bool = True
    section_compare_max_tokens: int = 48_000
    section_compare_max_section_chars: int = 32_000
    section_retrieval_concurrency: int = 2
    section_compare_concurrency: int = 2
    obligation_compare_concurrency: int = 2
    compare_policy_hit_mode: Literal["all_top_k", "category_aligned", "primary_only"] = "category_aligned"
    compare_max_policy_hits: int = 3
    compare_hit_min_relevance_score: float = 0.35
    compare_hit_allow_primary_fallback: bool = False
    compare_hit_trust_retrieval_gate: bool = True
    # FG1 — prefer top DPA/Privacy catalog doc on data-topic compares (default OFF).
    compare_prefer_catalog_privacy_hits: bool = False
    # FG2 — one scoped re-retrieve to preferred DPA/Privacy doc (default OFF).
    # Async retrieve path only; implies prefer-filter at compare when ON.
    compare_prefer_privacy_rerestrieve: bool = False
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
    # Within one multi_retrieve attempt: max concurrent of recall|fts|categories (1=serial).
    # Parallel=3 × section_retrieval_concurrency stampedes the MCP semaphore (W1: 31 timeouts).
    mcp_search_path_concurrency: int = 1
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
    # Policy MCP fail → unique quote match in same policy doc only.
    # Kill-switch: GROUNDING_POLICY_SECTION_RESOLVE_ON_FAIL=false
    # Phase 3 gate (2026-07-20): cite 8→4 with this ON.
    grounding_policy_section_resolve_on_fail: bool = True
    # Aggressive populate retry (min_token_overlap=1) at compare emit.
    # Kill-switch: GROUNDING_POLICY_QUOTE_BACKFILL_FROM_HIT=false
    grounding_policy_quote_backfill_from_hit: bool = True
    # When policy_document_id missing: bind from hit where policy_quote uniquely
    # matches parent text. Fixes playbook ids like pol_liability.
    # Kill-switch: GROUNDING_POLICY_DOCUMENT_ID_BACKFILL_FROM_HIT=false
    grounding_policy_document_id_backfill_from_hit: bool = True
    conflict_emit_on_skip: bool = False

    engine_diagnosis_enabled: bool = True
    # Phase G — optional baseline profile for funnel interpretation (empty = off)
    baseline_profile: str = ""
    # Opt-in compare aggressiveness. default = unchanged prod gates.
    # REVIEW_COMPARE_PROFILE=max_compare applies the max-compare knob pack
    # (explicit per-knob env vars still win).
    review_compare_profile: Literal["default", "max_compare"] = "default"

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
    # Step3 O2 — accept section-hit reuse when seeded hits already evidence-compare (default OFF).
    obligation_retrieval_reuse_if_evidence_sufficient: bool = False
    # Step3 O3 — pass section_bundle into expand_mode retrieve so reuse can fire (default OFF).
    obligation_retrieval_expand_section_reuse: bool = False
    # MSO-Lite (default OFF) — production-safe pack:
    # 1) serial_hybrid: run section retrieval before obligation retrieval (reuse can see hits)
    # 2) when section seeds fail early-accept, union score/family-filtered seeds into MCP hits
    # Does NOT enable full merged section+obligation LLM compare.
    # H1 disposition (2026-07-24): KEEP_OFF after H0 quote audit (false_rescue 15-o0).
    # Formal scorecard PASS is not ship evidence. Opt-in only via MSO_LITE_ENABLED /
    # smoke --mso-lite. Do not flip this default without explicit approval + H0-clean audit.
    mso_lite_enabled: bool = False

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
    # SQ-LLM — piggyback section retrieval queries on obligation extract (default OFF).
    # Zero extra LLM calls; quality-gated; ignored when false even if model emits them.
    section_retrieval_llm_queries_from_extract: bool = False
    section_retrieval_llm_query_max_queries: int = 3
    section_retrieval_llm_query_max_chars: int = 120
    section_retrieval_llm_query_min_chars: int = 12
    section_retrieval_llm_query_min_tokens: int = 3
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
    obligation_retrieval_concurrency: int = 2
    obligation_retrieval_max_queries: int = 4
    obligation_retrieval_union_top_k: int = 20
    obligation_retrieval_keep_best_fallback: bool = True
    obligation_retrieval_adaptive_ladder: bool = True
    obligation_retrieval_parallel_queries: bool = True
    obligation_retrieval_weak_expand_probe_only: bool = False
    # RW1 — consent only: narrow fence to Privacy/DPA candidates + consent queries.
    # Default OFF. Does NOT enable compare-time FG1 prefer. No floor changes.
    obligation_consent_privacy_retrieve_bias: bool = False
    # H2 — policy_quote ↔ obligation topic guard (false-C). Default OFF until A/B.
    # C/NC + marketing/off-topic quote → INC (quotes kept). No FG prefer / floor cuts.
    # Opt-in: OBLIGATION_POLICY_QUOTE_TOPIC_GUARD_ENABLED=true or smoke --h2-policy-quote-guard
    obligation_policy_quote_topic_guard_enabled: bool = False
    obligation_policy_quote_topic_guard_counter_only: bool = False
    # Phase C L2 — all default OFF / None (no prod behavior change until pilot enable).
    obligation_retrieval_ladder_exit_min_score: float | None = None
    obligation_retrieval_exit_after_relevance_enabled: bool = False
    obligation_retrieval_family_coverage_exit_enabled: bool = False
    # Phase C L1 — offline/sampled shadow only; default OFF (never on in normal prod).
    obligation_retrieval_ladder_shadow_enabled: bool = False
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
    # Step2 E2 — if exhausted-defer bar already met, compare without paying expand (default OFF).
    evidence_expand_early_defer_enabled: bool = False
    # Step2 E3 — skip hopeless expand → IPC (0 hits + no fenced candidates); default OFF.
    evidence_expand_skip_hopeless_enabled: bool = False
    # PR-01 — defer lexical veto to compare LLM when rerank score is strong
    evidence_rerank_bypass_enabled: bool = True
    evidence_rerank_bypass_min_confidence: float = 0.55
    # When catalog match returns candidates, retrieve + gate on hits instead of hard IPC.
    evidence_compare_on_catalog_candidates: bool = True

    obligation_compare_enabled: bool = True
    obligation_compare_batch_size: int = 24
    obligation_compare_max_tokens: int = 48_000
    obligation_compare_max_obligation_chars: int = 3000
    # Opt-in product-family fence (default OFF). Stamp comes from ingest tagger;
    # review only reads metadata — no extra LLM.
    product_family_fence_enabled: bool = False
    # Fix B — skip section LLM only when obligation has trusted same-family C/NC.
    # Default OFF = classic ipc_fallback (IPC/INC-only backup).
    section_backup_require_trusted_decisive: bool = False
    # IPC0-R — v2 prompt gated until E-LLM1 experiment
    obligation_compare_prompt_v2_enabled: bool = False
    # Opt-in decisive-lite compare prompts (less INCONCLUSIVE bias). Default OFF = prod unchanged.
    # Loads section_compare_decisive.md / obligation_compare_*_decisive.md when true.
    compare_decisive_bias_enabled: bool = False
    # IPC3 E-BP2 — boilerplate substantive override (default off)
    ipc3_boilerplate_substantive_override_enabled: bool = False
    # IPC3 E-EV1 — semantic overlap gate (default off; calibrate before enable)
    evidence_semantic_overlap_enabled: bool = False
    evidence_min_semantic_overlap: float = 0.72
    # IPC3 — defer low_routing_confidence IPC when rerank + catalog candidates are strong
    evidence_low_routing_rerank_defer_enabled: bool = True
    # R-LC1 — opt-in behavior change (default OFF = prod unchanged).
    # When True: if planner conf < obligation_compare_min_routing_confidence and
    # catalog-strong fails, allow compare only via *strict* defer (full lexical overlap
    # + catalog score floor). Does NOT lower global confidence floors.
    # Kill-switch / leave OFF until R-LC0 shadow shows a safe class-B pocket.
    evidence_low_routing_min_conf_defer_enabled: bool = False
    # Catalog top score must be >= catalog_match_min_score * this ratio (1.0 = full floor).
    evidence_low_routing_strict_catalog_score_ratio: float = 1.0
    # IPC6-EV1 — after expand exhausted, marginal hits defer to compare LLM
    evidence_expand_exhausted_defer_enabled: bool = True
    evidence_expand_exhausted_min_score_ratio: float = 0.85
    # IPC4 — catalog fenced strong + retrieval hits → compare (planner confidence not required)
    evidence_catalog_strong_defer_enabled: bool = True
    obligation_section_cutover_mode: Literal["skip", "legacy_parallel", "ipc_fallback"] = "ipc_fallback"

    routing_cache_enabled: bool = True
    routing_cache_ttl_seconds: int = 300
    routing_plan_cache_max_entries: int = 500
    # IDX-R1: catalog snapshot cache must key by concrete generation (never tenant|active).
    # Kill-switch: ROUTING_CATALOG_REQUIRE_CONCRETE_GENERATION=false (≤14 days emergency).
    routing_catalog_require_concrete_generation: bool = True
    max_obligations_per_review: int = 200
    max_obligations_per_section: int = 8
    obligations_summary_enabled: bool = True
    obligations_summary_max_items: int = 50
    obligations_summary_max_text_chars: int = 500
    counsel_highlights_enabled: bool = True
    counsel_highlights_max_items: int = 15
    counsel_highlights_max_obligation_inputs: int = 24
    counsel_highlights_max_tokens: int = 3072
    counsel_highlights_parse_retry: bool = True
    counsel_highlights_obligation_text_max_chars: int = 600
    counsel_highlights_retry_backoff_seconds: float = 0.5
    counsel_highlights_split_batches: bool = False  # escape hatch; not default-wired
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


# Max-compare profile: loosen pre-compare gates. Default profile does nothing.
# Explicit env for each knob always wins (same pattern as rate-limit profile).
# Values: float | bool | int (hits cap is int; floors are float).
_MAX_COMPARE_KNOBS: tuple[tuple[str, str, float | bool | int], ...] = (
    ("obligation_compare_min_routing_confidence", "OBLIGATION_COMPARE_MIN_ROUTING_CONFIDENCE", 0.15),
    ("routing_compare_min_confidence", "ROUTING_COMPARE_MIN_CONFIDENCE", 0.50),
    ("catalog_match_min_score", "CATALOG_MATCH_MIN_SCORE", 0.12),
    ("ipc3_catalog_marginal_compare_enabled", "IPC3_CATALOG_MARGINAL_COMPARE_ENABLED", True),
    ("ipc3_catalog_marginal_min_score", "IPC3_CATALOG_MARGINAL_MIN_SCORE", 0.10),
    ("evidence_min_score", "EVIDENCE_MIN_SCORE", 0.20),
    ("compare_hit_min_relevance_score", "COMPARE_HIT_MIN_RELEVANCE_SCORE", 0.20),
    ("evidence_min_concept_overlap", "EVIDENCE_MIN_CONCEPT_OVERLAP", 0.05),
    ("policy_coverage_min_score", "POLICY_COVERAGE_MIN_SCORE", 0.15),
    ("evidence_low_routing_min_conf_defer_enabled", "EVIDENCE_LOW_ROUTING_MIN_CONF_DEFER_ENABLED", True),
    ("evidence_low_routing_strict_catalog_score_ratio", "EVIDENCE_LOW_ROUTING_STRICT_CATALOG_SCORE_RATIO", 0.70),
    # Hit volume only — more policy snippets in compare prompt (not score floors).
    ("compare_max_policy_hits", "COMPARE_MAX_POLICY_HITS", 5),
)


def max_compare_knob_pack() -> dict[str, float | bool | int]:
    """Public knob pack for tests / docs (does not apply settings)."""
    return {field: value for field, _env, value in _MAX_COMPARE_KNOBS}


def _apply_max_compare_profile(settings: ReviewSettings) -> ReviewSettings:
    """Opt-in: REVIEW_COMPARE_PROFILE=max_compare. Prod default leaves gates unchanged."""
    profile = (settings.review_compare_profile or "default").strip().lower()
    if profile != "max_compare":
        return settings
    updates: dict[str, float | bool | int] = {}
    for field, env_name, value in _MAX_COMPARE_KNOBS:
        if env_name in os.environ:
            continue
        updates[field] = value
    if not updates:
        return settings
    logger.info(
        "review_compare_profile=max_compare applied knobs=%s",
        sorted(updates.keys()),
    )
    return settings.model_copy(update=updates)


def resolve_retrieval_profile_label(resolved: ReviewSettings | None = None) -> str:
    """Label whether retrieval knobs match code defaults, env override, or SR-01 smoke bootstrap."""
    settings = resolved or ReviewSettings()
    opt_out = os.getenv("SR01_RETRIEVAL_OPT_OUT", "").strip().lower() in ("1", "true", "yes")
    bootstrap_applied = os.getenv("SR01_RETRIEVAL_BOOTSTRAP_APPLIED", "").strip().lower() in (
        "1",
        "true",
        "yes",
    )
    if bootstrap_applied and not opt_out:
        return "sr01_smoke"

    mf_default = ReviewSettings.model_fields["retrieval_meaning_first_enabled"].default
    hf_default = ReviewSettings.model_fields["retrieval_category_hard_filter"].default
    if (
        settings.retrieval_meaning_first_enabled != mf_default
        or settings.retrieval_category_hard_filter != hf_default
    ):
        return "env_override"
    return "code_default"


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
    fusion_weight = float(getattr(core, "reranker_fusion_retrieval_weight", 0.10))
    sr01_opt_out = os.getenv("SR01_RETRIEVAL_OPT_OUT", "")
    bootstrap_applied = os.getenv("SR01_RETRIEVAL_BOOTSTRAP_APPLIED", "").strip().lower() in (
        "1",
        "true",
        "yes",
    )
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
        "gap_boilerplate_skip_compare": resolved.gap_boilerplate_skip_compare,
        "gap_boilerplate_soft_type_allowlist_compare": (
            resolved.gap_boilerplate_soft_type_allowlist_compare
        ),
        "gap_boilerplate_soft_compare_types": resolved.gap_boilerplate_soft_compare_types,
        "gap_boilerplate_force_compare_compatible_hits_only": (
            resolved.gap_boilerplate_force_compare_compatible_hits_only
        ),
        "compare_policy_hit_mode": resolved.compare_policy_hit_mode,
        "compare_max_policy_hits": resolved.compare_max_policy_hits,
        "compare_prefer_catalog_privacy_hits": resolved.compare_prefer_catalog_privacy_hits,
        "compare_prefer_privacy_rerestrieve": resolved.compare_prefer_privacy_rerestrieve,
        "guard_pass_enabled": resolved.guard_pass_enabled,
        "guard_pass_batch_size": resolved.guard_pass_batch_size,
        "quote_repair_batch_enabled": resolved.quote_repair_batch_enabled,
        "quote_repair_batch_size": resolved.quote_repair_batch_size,
        "grounding_policy_section_resolve_on_fail": (
            resolved.grounding_policy_section_resolve_on_fail
        ),
        "grounding_policy_quote_backfill_from_hit": (
            resolved.grounding_policy_quote_backfill_from_hit
        ),
        "grounding_policy_document_id_backfill_from_hit": (
            resolved.grounding_policy_document_id_backfill_from_hit
        ),
        "grounding_section_resolve_ground_enabled": (
            resolved.grounding_section_resolve_ground_enabled
        ),
        "grounding_ipc_mark_ungrounded": resolved.grounding_ipc_mark_ungrounded,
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
        "obligation_retrieval_reuse_if_evidence_sufficient": (
            resolved.obligation_retrieval_reuse_if_evidence_sufficient
        ),
        "obligation_retrieval_expand_section_reuse": (
            resolved.obligation_retrieval_expand_section_reuse
        ),
        "mso_lite_enabled": resolved.mso_lite_enabled,
        "obligation_consent_privacy_retrieve_bias": (
            resolved.obligation_consent_privacy_retrieve_bias
        ),
        "obligation_policy_quote_topic_guard_enabled": (
            resolved.obligation_policy_quote_topic_guard_enabled
        ),
        "obligation_policy_quote_topic_guard_counter_only": (
            resolved.obligation_policy_quote_topic_guard_counter_only
        ),
        "obligation_retrieval_enabled": resolved.obligation_retrieval_enabled,
        "obligation_retrieval_adaptive_ladder": resolved.obligation_retrieval_adaptive_ladder,
        "obligation_retrieval_parallel_queries": resolved.obligation_retrieval_parallel_queries,
        "obligation_retrieval_max_queries": resolved.obligation_retrieval_max_queries,
        "obligation_retrieval_keep_best_fallback": resolved.obligation_retrieval_keep_best_fallback,
        "obligation_relevance_use_lexical_categories": (
            resolved.obligation_relevance_use_lexical_categories
        ),
        "obligation_relevance_fallback_on_overlap_miss": (
            resolved.obligation_relevance_fallback_on_overlap_miss
        ),
        "obligation_retrieval_ladder_exit_min_score_set": (
            resolved.obligation_retrieval_ladder_exit_min_score is not None
        ),
        "obligation_retrieval_ladder_exit_min_score": float(
            resolved.obligation_retrieval_ladder_exit_min_score
            if resolved.obligation_retrieval_ladder_exit_min_score is not None
            else resolved.evidence_min_score
        ),
        "obligation_retrieval_exit_after_relevance_enabled": (
            resolved.obligation_retrieval_exit_after_relevance_enabled
        ),
        "obligation_retrieval_family_coverage_exit_enabled": (
            resolved.obligation_retrieval_family_coverage_exit_enabled
        ),
        "obligation_retrieval_ladder_shadow_enabled": (
            resolved.obligation_retrieval_ladder_shadow_enabled
        ),
        "ipc3_boilerplate_substantive_override_enabled": (
            resolved.ipc3_boilerplate_substantive_override_enabled
        ),
        "evidence_min_hits": resolved.evidence_min_hits,
        "mcp_search_cache_enabled": resolved.mcp_search_cache_enabled,
        "mcp_http_max_connections": resolved.mcp_http_max_connections,
        "mcp_global_concurrency": resolved.mcp_global_concurrency,
        "mcp_search_path_concurrency": resolved.mcp_search_path_concurrency,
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
        "topic_mismatch_guard_enabled": resolved.topic_mismatch_guard_enabled,
        "compare_quote_label_topic_guard_enabled": (
            resolved.compare_quote_label_topic_guard_enabled
        ),
        "compare_quote_label_topic_counter_only": (
            resolved.compare_quote_label_topic_counter_only
        ),
        "compare_quote_label_topic_guard_on_findings": (
            resolved.compare_quote_label_topic_guard_on_findings
        ),
        "guard_fail_cite_strip_enabled": resolved.guard_fail_cite_strip_enabled,
        "guard_fail_cite_strip_sources": resolved.guard_fail_cite_strip_sources,
        "equivalence_guard_enabled": resolved.equivalence_guard_enabled,
        "final_verify_unclear_recompare_enabled": resolved.final_verify_unclear_recompare_enabled,
        "final_verify_coverage_gate_recompare_enabled": (
            resolved.final_verify_coverage_gate_recompare_enabled
        ),
        "baseline_profile": resolved.baseline_profile or "",
        "review_compare_profile": resolved.review_compare_profile or "default",
        "section_retrieval_llm_queries_from_extract": (
            resolved.section_retrieval_llm_queries_from_extract
        ),
        "compare_decisive_bias_enabled": resolved.compare_decisive_bias_enabled,
        "product_family_fence_enabled": resolved.product_family_fence_enabled,
        "section_backup_require_trusted_decisive": (
            resolved.section_backup_require_trusted_decisive
        ),
        "obligation_compare_min_routing_confidence": (
            resolved.obligation_compare_min_routing_confidence
        ),
        "routing_compare_min_confidence": resolved.routing_compare_min_confidence,
        "catalog_match_min_score": resolved.catalog_match_min_score,
        "ipc3_catalog_marginal_compare_enabled": (
            resolved.ipc3_catalog_marginal_compare_enabled
        ),
        "policy_coverage_min_score": resolved.policy_coverage_min_score,
        "compare_hit_min_relevance_score": resolved.compare_hit_min_relevance_score,
        "routing_alias_min_score": resolved.routing_alias_min_score,
        "evidence_min_score": resolved.evidence_min_score,
        "evidence_min_concept_overlap": resolved.evidence_min_concept_overlap,
        "evidence_expand_max_rounds": resolved.evidence_expand_max_rounds,
        "evidence_expand_early_defer_enabled": (
            resolved.evidence_expand_early_defer_enabled
        ),
        "evidence_expand_skip_hopeless_enabled": (
            resolved.evidence_expand_skip_hopeless_enabled
        ),
        "evidence_rerank_bypass_enabled": resolved.evidence_rerank_bypass_enabled,
        "evidence_low_routing_min_conf_defer_enabled": (
            resolved.evidence_low_routing_min_conf_defer_enabled
        ),
        "evidence_low_routing_strict_catalog_score_ratio": (
            resolved.evidence_low_routing_strict_catalog_score_ratio
        ),
        "catalog_match_max_candidates": resolved.catalog_match_max_candidates,
        "obligation_retrieval_union_top_k": resolved.obligation_retrieval_union_top_k,
        "routing_discovery_before_match": resolved.routing_discovery_before_match,
        "recovery_promote_obligation_ipc_gaps": resolved.recovery_promote_obligation_ipc_gaps,
        "retrieval_final_top_k": resolved.retrieval_final_top_k,
        "retrieval_skip_fts_when_dense_meta_ok": (
            resolved.retrieval_skip_fts_when_dense_meta_ok
        ),
        "retrieval_skip_fts_tenant_allowlist": (
            resolved.retrieval_skip_fts_tenant_allowlist
        ),
        "retrieval_fts_compact_query_enabled": (
            resolved.retrieval_fts_compact_query_enabled
        ),
        "retrieval_fts_compact_query_max_terms": (
            resolved.retrieval_fts_compact_query_max_terms
        ),
        "retrieval_category_hard_filter": resolved.retrieval_category_hard_filter,
        "retrieval_meaning_first_enabled": resolved.retrieval_meaning_first_enabled,
        "retrieval_section_query_max_chars": resolved.retrieval_section_query_max_chars,
        "retrieval_scope_fallback_on_category_miss": (
            resolved.retrieval_scope_fallback_on_category_miss
        ),
        "retrieval_category_filter_fallback": resolved.retrieval_category_filter_fallback,
        "retrieval_use_categories_expanded": resolved.retrieval_use_categories_expanded,
        "retrieval_skip_hard_filter_for_general": resolved.retrieval_skip_hard_filter_for_general,
        "retrieval_compact_concept_query_enabled": (
            resolved.retrieval_compact_concept_query_enabled
        ),
        "retrieval_compact_concept_query_max_chars": (
            resolved.retrieval_compact_concept_query_max_chars
        ),
        "retrieval_meaning_first_keeps_category_filter": (
            resolved.retrieval_meaning_first_keeps_category_filter
        ),
        "retrieval_dynamic_fusion_enabled": resolved.retrieval_dynamic_fusion_enabled,
        "retrieval_fusion_named_policy_weight": resolved.retrieval_fusion_named_policy_weight,
        "retrieval_fusion_title_heavy_weight": resolved.retrieval_fusion_title_heavy_weight,
        "reranker_fusion_retrieval_weight": fusion_weight,
        "compare_hit_allow_primary_fallback": resolved.compare_hit_allow_primary_fallback,
        "sr01_retrieval_opt_out": sr01_opt_out,
        "sr01_bootstrap_applied": bootstrap_applied,
        "retrieval_profile_label": resolve_retrieval_profile_label(resolved),
        "reranker_enabled": core.reranker_enabled,
        "reranker_backend": reranker_backend,
    }


_settings_cache: ReviewSettings | None = None
_settings_cached_at: float = 0.0
_runtime_review_override: ReviewSettings | None = None
_SETTINGS_TTL = float(os.getenv("SETTINGS_CACHE_TTL_SECONDS", "30"))


def set_runtime_review_override(settings: ReviewSettings | None) -> None:
    """Per-review settings snapshot (PCOV-1). Cleared in run_review finally."""
    global _runtime_review_override
    _runtime_review_override = settings


def get_settings() -> ReviewSettings:
    global _settings_cache, _settings_cached_at
    if _runtime_review_override is not None:
        return _runtime_review_override
    now = time.monotonic()
    if _settings_cache is not None and (now - _settings_cached_at) < _SETTINGS_TTL:
        return _settings_cache
    settings = _apply_max_compare_profile(_apply_rate_limit_profile(ReviewSettings()))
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
