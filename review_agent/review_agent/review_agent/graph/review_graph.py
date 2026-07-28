"""Compiled LangGraph review pipeline — section-first with optional parallel hybrid (PF-1C)."""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from functools import partial

from langgraph.graph import END, START, StateGraph

from review_agent.clients.document_client import DocumentMCPClient
from review_agent.clients.memory_client import MemoryMCPClient
from review_agent.config import (
    ReviewSettings,
    build_runtime_settings_snapshot,
    get_settings,
    set_runtime_review_override,
)
from review_agent.graph.counsel_highlights_nodes import counsel_highlights_node
from review_agent.graph.obligation_nodes import obligation_extract_node
from review_agent.graph.obligation_compare_nodes import obligation_compare_node
from review_agent.graph.obligation_retrieval_nodes import (
    evidence_sufficiency_node,
    obligation_retrieval_node,
)
from review_agent.graph.routing_nodes import catalog_match_node, semantic_route_node
from review_agent.graph.discovery_nodes import contract_routing_node, policy_discovery_node
from review_agent.graph.memory_nodes import load_memory_node, save_review_memory_node
from review_agent.graph.pipeline_join_nodes import pre_compare_join_node
from review_agent.graph.section_compare_nodes import (
    final_gap_verify_node,
    merge_section_findings_node,
    section_compare_llm_node,
)
from review_agent.graph.section_retrieval_nodes import section_policy_retrieval_node
from review_agent.graph.nodes import (
    clause_detection_node,
    contract_parser_node,
    grounding_node,
    index_policies_node,
    report_node,
)
from review_agent.graph.review_inputs import validate_review_inputs
from review_agent.observability.context import bind_review_context, clear_review_context
from review_agent.observability.logging import configure_review_logging
from review_agent.observability.metrics import configure_metrics, record_review_duration
from review_agent.observability.timing import wrap_node
from review_agent.services.pipeline_mode import hybrid_obligation_path_active, parallel_pipeline_active
from review_agent.services.runtime_review_adjustment import (
    apply_runtime_review_adjustments,
    estimate_reviewable_section_count,
    estimate_reviewable_section_count_from_index,
)
from review_agent.services.review_preflight import run_review_preflight
from review_agent.services.review_timeout import resolve_review_timeout_seconds
from review_agent.state.review_state import ReviewState

logger = logging.getLogger(__name__)


def _add_timed_node(graph: StateGraph, name: str, fn, **kwargs) -> None:
    graph.add_node(name, wrap_node(name, partial(fn, **kwargs)))


def _register_nodes(
    graph: StateGraph,
    *,
    client: DocumentMCPClient,
    memory_client: MemoryMCPClient | None,
    include_obligation: bool,
    include_join: bool,
) -> None:
    _add_timed_node(graph, "load_memory", load_memory_node, memory_client=memory_client)
    _add_timed_node(graph, "contract_parser", contract_parser_node, client=client)
    _add_timed_node(graph, "clause_detection", clause_detection_node, client=client)
    _add_timed_node(graph, "obligation_extract", obligation_extract_node, client=client)
    _add_timed_node(graph, "semantic_route", semantic_route_node, client=client)
    _add_timed_node(graph, "catalog_match", catalog_match_node, client=client)
    _add_timed_node(graph, "contract_routing", contract_routing_node, client=client)
    _add_timed_node(graph, "policy_discovery", policy_discovery_node, client=client)
    _add_timed_node(graph, "index_policies", index_policies_node, client=client)
    if include_obligation:
        _add_timed_node(graph, "obligation_retrieval", obligation_retrieval_node, client=client)
        _add_timed_node(graph, "evidence_sufficiency", evidence_sufficiency_node, client=client)
        _add_timed_node(graph, "obligation_compare", obligation_compare_node, client=client)
    if include_join:
        _add_timed_node(graph, "pre_compare_join", pre_compare_join_node)
    _add_timed_node(
        graph,
        "section_policy_retrieval",
        section_policy_retrieval_node,
        client=client,
    )
    _add_timed_node(graph, "section_compare_llm", section_compare_llm_node, client=client)
    _add_timed_node(
        graph,
        "merge_section_findings",
        merge_section_findings_node,
        client=client,
    )
    _add_timed_node(graph, "final_gap_verify", final_gap_verify_node, client=client)
    _add_timed_node(graph, "grounding", grounding_node, client=client)
    _add_timed_node(graph, "counsel_highlights", counsel_highlights_node, client=client)
    _add_timed_node(graph, "report", report_node, client=client)
    _add_timed_node(graph, "save_memory", save_review_memory_node, memory_client=memory_client)


def _wire_upstream(graph: StateGraph, *, discovery_before_match: bool) -> None:
    graph.add_edge(START, "load_memory")
    graph.add_edge("load_memory", "contract_parser")
    graph.add_edge("contract_parser", "clause_detection")
    graph.add_edge("clause_detection", "obligation_extract")
    if discovery_before_match:
        graph.add_edge("obligation_extract", "contract_routing")
        graph.add_edge("contract_routing", "policy_discovery")
        graph.add_edge("policy_discovery", "semantic_route")
        graph.add_edge("semantic_route", "catalog_match")
        graph.add_edge("catalog_match", "index_policies")
    else:
        graph.add_edge("obligation_extract", "semantic_route")
        graph.add_edge("semantic_route", "catalog_match")
        graph.add_edge("catalog_match", "contract_routing")
        graph.add_edge("contract_routing", "policy_discovery")
        graph.add_edge("policy_discovery", "index_policies")


def _wire_tail(graph: StateGraph) -> None:
    graph.add_edge("merge_section_findings", "final_gap_verify")
    graph.add_edge("final_gap_verify", "grounding")
    graph.add_edge("grounding", "counsel_highlights")
    graph.add_edge("counsel_highlights", "report")
    graph.add_edge("report", "save_memory")
    graph.add_edge("save_memory", END)


def _wire_section_only_post_index(graph: StateGraph) -> None:
    graph.add_edge("index_policies", "section_policy_retrieval")
    graph.add_edge("section_policy_retrieval", "section_compare_llm")
    graph.add_edge("section_compare_llm", "merge_section_findings")


def _wire_serial_hybrid_post_index(
    graph: StateGraph,
    *,
    mso_lite: bool = False,
) -> None:
    """Serial hybrid post-index edges.

    Default: obligation path before section retrieval (legacy).
    MSO-Lite: section retrieval first so obligation reuse can see section hits,
    then obligation compare, then section compare (section bundles already in state).
    """
    if mso_lite:
        graph.add_edge("index_policies", "section_policy_retrieval")
        graph.add_edge("section_policy_retrieval", "obligation_retrieval")
        graph.add_edge("obligation_retrieval", "evidence_sufficiency")
        graph.add_edge("evidence_sufficiency", "obligation_compare")
        graph.add_edge("obligation_compare", "section_compare_llm")
        graph.add_edge("section_compare_llm", "merge_section_findings")
        return
    graph.add_edge("index_policies", "obligation_retrieval")
    graph.add_edge("obligation_retrieval", "evidence_sufficiency")
    graph.add_edge("evidence_sufficiency", "obligation_compare")
    graph.add_edge("obligation_compare", "section_policy_retrieval")
    graph.add_edge("section_policy_retrieval", "section_compare_llm")
    graph.add_edge("section_compare_llm", "merge_section_findings")


def _wire_parallel_hybrid_post_index(graph: StateGraph) -> None:
    """PG-1: section retrieval before obligation retrieval (hit reuse / skip-resolved)."""
    graph.add_edge("index_policies", "section_policy_retrieval")
    graph.add_edge("section_policy_retrieval", "obligation_retrieval")
    graph.add_edge("obligation_retrieval", "evidence_sufficiency")
    graph.add_edge("evidence_sufficiency", "pre_compare_join")
    graph.add_edge("pre_compare_join", "section_compare_llm")
    graph.add_edge("pre_compare_join", "obligation_compare")
    graph.add_edge("section_compare_llm", "merge_section_findings")
    graph.add_edge("obligation_compare", "merge_section_findings")


def resolve_pipeline_wiring(
    tenant_id: str,
    settings: ReviewSettings | None = None,
) -> str:
    """Return wiring key: section_only | serial_hybrid | parallel_hybrid."""
    cfg = settings or get_settings()
    if not hybrid_obligation_path_active(tenant_id, cfg):
        return "section_only"
    if parallel_pipeline_active(tenant_id, cfg):
        return "parallel_hybrid"
    return "serial_hybrid"


def build_review_graph(
    client: DocumentMCPClient,
    memory_client: MemoryMCPClient | None = None,
    *,
    tenant_id: str = "",
):
    """Build section-first compliance review graph for tenant pipeline mode."""
    settings = get_settings()
    wiring = resolve_pipeline_wiring(tenant_id, settings)
    include_obligation = wiring != "section_only"
    include_join = wiring == "parallel_hybrid"

    graph = StateGraph(ReviewState)
    _register_nodes(
        graph,
        client=client,
        memory_client=memory_client,
        include_obligation=include_obligation,
        include_join=include_join,
    )
    _wire_upstream(graph, discovery_before_match=settings.routing_discovery_before_match)
    if wiring == "section_only":
        _wire_section_only_post_index(graph)
    elif wiring == "parallel_hybrid":
        _wire_parallel_hybrid_post_index(graph)
    else:
        _wire_serial_hybrid_post_index(
            graph,
            mso_lite=bool(settings.mso_lite_enabled),
        )
    _wire_tail(graph)
    return graph.compile()


async def run_review(
    *,
    client: DocumentMCPClient,
    tenant_id: str,
    contract_document_id: str | None = None,
    contract_text: str | None = None,
    contract_title: str = "Contract",
    policy_document_ids: list[str] | None = None,
    policy_scope: str | None = None,
    contract_type: str | None = None,
    policy_type: str | None = None,
    memory_client: MemoryMCPClient | None = None,
    memory_context: str = "",
    thread_id: str | None = None,
    timeout_seconds: float | None = None,
) -> ReviewState:
    """Run section-first review graph."""
    get_settings.cache_clear()
    from review_agent.services.mcp_search_cache import (
        bind_review_search_cache,
        clear_mcp_search_cache,
    )
    from review_agent.services.review_index_pin import (
        ReviewIndexPin,
        bind_review_index_pin,
        clear_review_index_pin,
    )
    from review_agent.services.routing_cache import clear_routing_cache

    clear_mcp_search_cache()
    clear_review_index_pin()
    from review_agent.resilience.circuit_breaker import reset_breaker_open_events

    reset_breaker_open_events()
    from review_agent.resilience.mcp_limiter import reset_mcp_limiter_stats

    reset_mcp_limiter_stats()
    from review_agent.resilience.failure_policy import (
        enrich_compliance_stats_with_posture,
        reset_review_llm_counters,
    )

    reset_review_llm_counters()
    settings = get_settings()
    scope = (policy_scope or settings.review_policy_scope or "indexed").strip().lower()
    if scope in ("indexed", "session", "request"):
        scope_val = "indexed" if scope == "indexed" else "request"
        settings = settings.model_copy(update={"review_policy_scope": scope_val})

    configure_review_logging(json_logs=settings.review_log_json)
    configure_metrics(settings.review_metrics_enabled)

    from review_agent.errors import FatalPipelineError
    from review_agent.services.review_index_lease import run_with_index_lease_heartbeat

    parsed_doc_id, normalized_policy_ids, input_warnings = validate_review_inputs(
        contract_document_id=contract_document_id,
        contract_text=contract_text,
        policy_document_ids=policy_document_ids,
        policy_scope=settings.review_policy_scope,
    )
    session_id = thread_id or str(uuid.uuid4())
    bind_review_context(tenant_id=tenant_id, thread_id=session_id)

    # Pin the index generation before any indexed MCP read (section estimate,
    # preflight, graph retrieval). Fail closed — no silent generation=0 fallback.
    pinned_generation = 0
    pinned_fingerprint = ""
    pinned_catalog_hash = ""
    lease_acquired = False
    lease_ttl = max(3600, int(settings.review_agent_timeout_seconds or 3600))
    try:
        lease = await client.acquire_index_lease(
            tenant_id=tenant_id,
            review_id=session_id,
            ttl_seconds=lease_ttl,
        )
        lease_acquired = True
        pinned_generation = int(lease.index_generation)
        pinned_fingerprint = str(lease.index_fingerprint_hash or "")
        pinned_catalog_hash = str(lease.catalog_snapshot_hash or "")
    except Exception as exc:  # noqa: BLE001
        raise FatalPipelineError(
            f"unable to acquire index generation lease for tenant={tenant_id}: {exc}"
        ) from exc

    bind_review_index_pin(
        ReviewIndexPin(
            tenant_id=tenant_id,
            review_id=session_id,
            index_generation=pinned_generation,
            index_fingerprint_hash=pinned_fingerprint,
            catalog_snapshot_hash=pinned_catalog_hash,
        )
    )
    bind_review_search_cache(
        review_id=session_id,
        index_generation=pinned_generation,
        index_fingerprint_hash=pinned_fingerprint,
        catalog_snapshot_hash=pinned_catalog_hash,
    )
    # Drop any stale in-process routing entries for this tenant before first read.
    from review_agent.services.routing_cache import invalidate_routing_cache_for_tenant

    invalidate_routing_cache_for_tenant(tenant_id)

    wall_start = time.perf_counter()
    wiring = "unknown"
    try:
        section_count = estimate_reviewable_section_count(contract_text)
        if (
            section_count is None
            and (contract_document_id or "").strip()
            and not (contract_text or "").strip()
        ):
            section_count = await estimate_reviewable_section_count_from_index(
                client,
                tenant_id=tenant_id,
                contract_document_id=str(contract_document_id).strip(),
                min_section_chars=settings.review_min_section_chars,
            )
        adjusted_settings, runtime_warnings = apply_runtime_review_adjustments(
            settings,
            reviewable_sections=section_count,
        )
        if adjusted_settings is not settings:
            set_runtime_review_override(adjusted_settings)
            settings = adjusted_settings
        else:
            set_runtime_review_override(settings)

        preflight_warnings = await run_review_preflight(
            client,
            preflight_enabled=settings.review_preflight_enabled,
            tenant_id=tenant_id,
            policy_document_ids=normalized_policy_ids or None,
            contract_document_id=parsed_doc_id,
            settings=settings,
        )
        wiring = resolve_pipeline_wiring(tenant_id, settings)
        logger.info(
            "review_started tenant_id=%s thread_id=%s pipeline_wiring=%s index_generation=%s",
            tenant_id,
            session_id,
            wiring,
            pinned_generation,
        )

        graph = build_review_graph(client, memory_client=memory_client, tenant_id=tenant_id)
        initial: ReviewState = {
            "tenant_id": tenant_id,
            "contract_document_id": parsed_doc_id,
            "contract_text": (contract_text or "").strip() or None,
            "contract_title": contract_title,
            "policy_document_ids": list(normalized_policy_ids),
            "contract_type": contract_type,
            "policy_type": policy_type,
            "index_generation": pinned_generation,
            "index_fingerprint_hash": pinned_fingerprint,
            "catalog_snapshot_hash": pinned_catalog_hash,
            "thread_id": session_id,
            "indexed_policies": [],
            "compliance_stats": {
                "runtime_settings": build_runtime_settings_snapshot(settings),
                "review_pipeline_wiring": wiring,
            },
            "contract_routing": {},
            "discovered_policies": [],
            "discovered_policy_document_ids": [],
            "discovery_warnings": [],
            "findings": [],
            "warnings": input_warnings + preflight_warnings + runtime_warnings,
            "memory_context": memory_context,
            "memory_hits": [],
            "section_retrieval_by_id": {},
            "section_review_sections": [],
            "section_compare_items": [],
            "gap_section_ids": [],
            "unclear_finding_ids": [],
            "unclear_recompare_finding_ids": [],
            "conflict_pairs": [],
            "section_coverage": {},
            "obligations": [],
            "obligation_extract_stats": {},
            "section_retrieval_queries_by_id": {},
            "obligation_routing_by_id": {},
            "obligation_catalog_match_by_id": {},
            "obligation_retrieval_by_id": {},
            "obligation_evidence_by_id": {},
            "obligation_compare_items": [],
            "obligation_findings": [],
            "counsel_highlights": [],
            "counsel_highlights_status": "empty",
            "counsel_highlights_stats": {},
        }
        config = {"configurable": {"thread_id": session_id}}
        effective_timeout = resolve_review_timeout_seconds(
            settings=settings,
            tenant_id=tenant_id,
            context_seconds=timeout_seconds,
        )
        try:
            invoke = (
                asyncio.wait_for(
                    graph.ainvoke(initial, config=config),
                    timeout=effective_timeout,
                )
                if effective_timeout and effective_timeout > 0
                else graph.ainvoke(initial, config=config)
            )
            result = await run_with_index_lease_heartbeat(
                invoke,
                client=client,
                tenant_id=tenant_id,
                review_id=session_id,
                ttl_seconds=lease_ttl,
            )
        except asyncio.TimeoutError:
            logger.warning(
                "review_timeout tenant_id=%s thread_id=%s limit_s=%s",
                tenant_id,
                session_id,
                effective_timeout,
            )
            wall_ms = round((time.perf_counter() - wall_start) * 1000, 2)
            timeout_reason = f"review_timeout after {effective_timeout}s"
            return {
                "tenant_id": tenant_id,
                "thread_id": session_id,
                "warnings": [timeout_reason],
                "findings": [],
                "incomplete": True,
                "incomplete_reasons": [timeout_reason],
                "response_usable": False,
                "error_code": "REVIEW_TIMEOUT",
                "compliance_stats": {
                    "review_timeout": True,
                    "review_timeout_seconds": effective_timeout,
                    "review_wall_ms": wall_ms,
                    "review_pipeline_wiring": wiring,
                },
            }
        stats = dict(result.get("compliance_stats") or {})
        wall_ms = round((time.perf_counter() - wall_start) * 1000, 2)
        stats["review_wall_ms"] = wall_ms
        stats["review_pipeline_wiring"] = wiring
        stats = enrich_compliance_stats_with_posture(stats)
        result["compliance_stats"] = stats
        record_review_duration(wall_ms / 1000.0)
        logger.info("review_completed wall_ms=%s wiring=%s", wall_ms, wiring)
        return result
    finally:
        if lease_acquired:
            try:
                await client.release_index_lease(tenant_id=tenant_id, review_id=session_id)
            except Exception as exc:  # noqa: BLE001
                logger.warning("failed to release index lease review_id=%s: %s", session_id, exc)
        clear_mcp_search_cache()
        clear_review_index_pin()
        set_runtime_review_override(None)
        get_settings.cache_clear()
        clear_review_context()
