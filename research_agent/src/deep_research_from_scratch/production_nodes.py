"""LangGraph nodes for production-grade research correctness layers."""

from __future__ import annotations

import asyncio
import logging

from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.runnables import RunnableConfig

from deep_research_from_scratch.config import config as app_config
from deep_research_from_scratch.entity_resolution.resolver import (
    resolve_entity,
    resolved_entity_from_config,
)
from deep_research_from_scratch.failure_mode import build_failure_report, make_failure
from deep_research_from_scratch.mcp_client import get_retrieval_client
from deep_research_from_scratch.research_classification import (
    classify_research_type,
    expand_queries_for_type,
    get_research_type_plan,
    get_retrieval_strategy,
    required_coverage_dimensions,
)
from deep_research_from_scratch.research_planner import format_plan_for_prompt, generate_research_plan
from deep_research_from_scratch.query_routing import classify_query_class, route_decision_to_state
from deep_research_from_scratch.retrieval_bridge import search_sources_batch_async
from deep_research_from_scratch.retrieval_recovery import build_recovery_queries, should_retry_retrieval
from deep_research_from_scratch.source_registry import RetrievedSource
from deep_research_from_scratch.state_scope import AgentState
from deep_research_from_scratch.status_stream import emit_think_step
from deep_research_from_scratch.temporal.law_selector import (
    extract_event_date,
    format_applicable_law_block,
    select_applicable_law,
)
from deep_research_from_scratch.validation.alignment import (
    average_alignment,
    filter_aligned_sources,
)
from deep_research_from_scratch.validation.contamination import (
    case_scope_key,
    filter_contaminated_sources,
)
from deep_research_from_scratch.validation.models import (
    ResearchPlanStep,
    ResearchQualityMetrics,
    ResolvedEntity,
)

logger = logging.getLogger(__name__)


def _safe_think(text: str) -> None:
    """Emit a think sub-step into the open 'scope' group, ignoring failures."""
    try:
        emit_think_step("scope", text)
    except Exception:
        pass


def _latest_user_text(state: AgentState) -> str:
    for msg in reversed(state.get("messages", []) or []):
        if getattr(msg, "type", None) == "human":
            return str(getattr(msg, "content", "") or "")
    return ""


def _collect_sources(state: AgentState) -> list[RetrievedSource]:
    sources: list[RetrievedSource] = []
    for item in state.get("retrieved_sources") or []:
        sources.append(item if isinstance(item, RetrievedSource) else RetrievedSource(**item))
    return sources


async def resolve_entities_node(state: AgentState, config: RunnableConfig) -> dict:
    """Resolve query entity with KB + LLM + retrieval verification."""
    if not app_config.ENABLE_ENTITY_RESOLUTION:
        return {}

    configurable = config.get("configurable") or {}
    preloaded = resolved_entity_from_config(configurable)
    query = configurable.get("original_query") or _latest_user_text(state)

    _safe_think("Identifying the legal entities in your query")

    try:
        client = get_retrieval_client()
    except Exception:
        client = None

    # When the platform gateway already resolved (and attempted to verify) the
    # entity, trust that result and skip re-verification. Re-running the
    # verification search here just duplicates a network round-trip the gateway
    # already paid for — a major contributor to the pre-research delay.
    resolved = await resolve_entity(
        query,
        messages=state.get("messages"),
        retrieval_client=client,
        skip_verification=bool(preloaded),
        preloaded=preloaded,
    )

    if resolved is None:
        return {}

    update: dict = {
        "resolved_entity": resolved,
        "case_scope_key": case_scope_key(resolved),
    }

    # Enrich brief context via expanded search terms in planned queries
    existing = list(state.get("planned_search_queries") or [])
    if resolved.expanded_search_terms:
        existing = existing + [t for t in resolved.expanded_search_terms if t not in existing]

    from deep_research_from_scratch.leading_case_seeds import leading_case_search_terms

    user_q = _latest_user_text(state)
    for term in leading_case_search_terms(user_q):
        if term not in existing:
            existing.append(term)
        site_q = f"site:indiankanoon.org {term}"
        if site_q not in existing:
            existing.append(site_q)

    if existing:
        update["planned_search_queries"] = existing[: app_config.NORMAL_MAX_SEARCH_QUERIES + 5]

    return update


async def resolve_temporal_law_node(state: AgentState, config: RunnableConfig) -> dict:
    if not app_config.ENABLE_TEMPORAL_LAW:
        return {}

    resolved = state.get("resolved_entity")
    brief = state.get("research_brief") or _latest_user_text(state)
    user_query = (config.get("configurable") or {}).get("original_query") or _latest_user_text(state)

    event_date = extract_event_date(brief, user_query, resolved)
    domain = resolved.domain if resolved else "criminal"
    laws = select_applicable_law(event_date, domain)
    return {"applicable_laws": laws}


def _build_research_type_steps(research_type, start_order: int) -> list[ResearchPlanStep]:
    """Convert the adaptive research-type plan into ResearchPlanStep objects."""
    steps: list[ResearchPlanStep] = []
    for offset, (objective, targets) in enumerate(get_research_type_plan(research_type)):
        steps.append(
            ResearchPlanStep(
                order=start_order + offset,
                objective=objective,
                coverage_targets=list(targets),
                search_hints=[],
            )
        )
    return steps


async def generate_research_plan_node(state: AgentState, config: RunnableConfig) -> dict:
    """Classify the research type, then build an adaptive plan + retrieval strategy.

    This node runs in BOTH the normal and deep graphs, so the adaptive research
    behavior (Phases 1-4) applies uniformly to both modes.
    """
    brief = state.get("research_brief") or _latest_user_text(state)
    user_query = (config.get("configurable") or {}).get("original_query") or _latest_user_text(state)
    resolved = state.get("resolved_entity")

    _safe_think("Planning the research approach")

    update: dict = {}

    # Phase 1 — research-type classification (deterministic, no LLM by default).
    research_type = None
    coverage_targets: list[str] = []
    type_queries: list[str] = []
    if app_config.ENABLE_RESEARCH_TYPE_CLASSIFICATION:
        research_type, rt_confidence = classify_research_type(brief, user_query)
        strategy = get_retrieval_strategy(research_type)
        coverage_targets = required_coverage_dimensions(research_type)
        # Phase 3 — type-aware query expansion seeds retrieval with the kinds of
        # sources synthesis will need (e.g. "differences" for comparisons).
        type_queries = expand_queries_for_type(
            user_query or brief, research_type, limit=strategy.breadth
        )
        update.update(
            {
                "research_type": research_type.value,
                "research_type_confidence": rt_confidence,
                "research_coverage_targets": coverage_targets,
                "retrieval_strategy": {
                    "name": strategy.name,
                    "breadth": strategy.breadth,
                    "seek_opposing": strategy.seek_opposing,
                    "multi_source": strategy.multi_source,
                    "single_best": strategy.single_best,
                    "description": strategy.description,
                },
            }
        )
        logger.info(
            "[research_type] %s (%.0f%%) -> strategy=%s",
            research_type.value,
            rt_confidence,
            strategy.name,
        )

    # Phase 2 — adaptive plan. Keep the legal topic-specific plan (entity/temporal
    # aware) and prepend the research-type plan steps so the brief carries both.
    plan = generate_research_plan(brief, resolved)
    if research_type is not None:
        type_steps = _build_research_type_steps(research_type, start_order=1)
        # Re-number the legal steps to follow the research-type steps.
        renumbered: list[ResearchPlanStep] = []
        for offset, step in enumerate(plan.steps):
            renumbered.append(
                step.model_copy(update={"order": len(type_steps) + 1 + offset})
            )
        plan.steps = type_steps + renumbered
        plan.topic_type = f"{research_type.value} / {plan.topic_type}"
        plan.summary = (
            f"{research_type.value} plan ({len(plan.steps)} steps): {plan.summary}"
        )
    update["research_plan"] = plan

    # Inject plan search hints + type-aware queries into planned queries.
    hints: list[str] = list(type_queries)
    for step in plan.steps:
        hints.extend(step.search_hints)
    if hints:
        existing = list(state.get("planned_search_queries") or [])
        for h in hints:
            if h and h not in existing:
                existing.append(h)
        update["planned_search_queries"] = existing[
            : app_config.NORMAL_MAX_SEARCH_QUERIES + 5
        ]

    # Query routing — tier, latency budget, model role, statute fast-path flag.
    if app_config.ENABLE_QUERY_ROUTING:
        route = classify_query_class(
            user_query=user_query,
            brief=brief,
            research_type=research_type.value if research_type is not None else state.get("research_type"),
            resolved_entity=resolved,
        )
        update.update(route_decision_to_state(route))
        logger.info(
            "[query_route] %s (%.0f%%) -> role=%s budget=%s fastpath=%s",
            route.query_class.value,
            route.confidence * 100,
            route.model_role,
            route.latency_budget,
            route.is_statute_fastpath,
        )

    return update


async def align_and_validate_sources_node(state: AgentState, config: RunnableConfig) -> dict:
    """Filter misaligned and contaminated sources after retrieval."""
    brief = state.get("research_brief") or ""
    resolved = state.get("resolved_entity")
    sources = _collect_sources(state)

    from deep_research_from_scratch.domain_policy import is_restricted_domain
    from deep_research_from_scratch.validation.domain_relevance import (
        filter_domain_irrelevant_sources,
    )

    sources = [s for s in sources if not is_restricted_domain(s.url or "")]

    aligned, alignment_results, rejected_align = filter_aligned_sources(sources, resolved, brief)
    clean, rejected_contam = filter_contaminated_sources(aligned, resolved, brief)
    clean, rejected_domain = filter_domain_irrelevant_sources(clean, brief)

    avg_align = average_alignment(alignment_results)
    metrics = state.get("research_metrics") or ResearchQualityMetrics()
    metrics.alignment_score = avg_align
    if resolved:
        metrics.entity_score = resolved.confidence

    return {
        "retrieved_sources": clean,
        "alignment_rejected_count": rejected_align + rejected_contam + rejected_domain,
        "research_metrics": metrics,
    }


async def retrieval_recovery_node(state: AgentState, config: RunnableConfig) -> dict:
    """Retry retrieval with expanded entity-aware queries."""
    resolved = state.get("resolved_entity")
    brief = state.get("research_brief") or ""
    prior = list(state.get("recovery_search_queries") or [])
    retries = state.get("retrieval_recovery_retries", 0)

    new_queries = build_recovery_queries(resolved, brief, prior)
    if not new_queries:
        return {"retrieval_recovery_retries": retries + 1}

    max_q = 3
    queries_to_run = new_queries[:max_q]
    attempted = list(prior) + queries_to_run

    results = await search_sources_batch_async(
        [(query, app_config.DEEP_BOOTSTRAP_RESULTS_PER_QUERY) for query in queries_to_run]
    )
    new_sources: list[RetrievedSource] = []
    for query, result in zip(queries_to_run, results):
        if isinstance(result, Exception):
            logger.warning("Recovery search failed for '%s': %s", query, result)
            continue
        new_sources.extend(result)

    update: dict = {
        "retrieval_recovery_retries": retries + 1,
        "recovery_search_queries": attempted,
    }
    if new_sources:
        update["retrieved_sources"] = new_sources
    return update


async def research_incomplete_node(state: AgentState, config: RunnableConfig) -> dict:
    failure = state.get("research_failure")
    if failure is None:
        failure = make_failure(
            "NO_ALIGNED_SOURCES",
            "Research could not be completed with verified, entity-aligned sources.",
            searches=state.get("recovery_search_queries") or [],
            required=["Authoritative primary sources matching the resolved entity"],
        )
    content = build_failure_report(failure)
    return {
        "final_report": content,
        "messages": [AIMessage(content=content)],
        "research_failure": failure,
    }


def route_after_alignment(state: AgentState) -> str:
    """Route to recovery, proceed, or failure."""
    sources = _collect_sources(state)
    resolved = state.get("resolved_entity")
    retries = state.get("retrieval_recovery_retries", 0)
    rejected = state.get("alignment_rejected_count", 0)

    aligned_count = len(sources)
    total_before = aligned_count + rejected

    if should_retry_retrieval(aligned_count, total_before, retries, resolved):
        return "retrieval_recovery"

    if aligned_count == 0 and resolved is not None:
        return "research_incomplete"

    return "proceed"


async def enrich_research_brief_context(state: AgentState, config: RunnableConfig) -> dict:
    """Append entity, plan, and temporal constraints to the research brief."""
    brief = state.get("research_brief") or ""
    if not brief:
        return {}
    enriched = enrich_brief_with_production_context(brief, state)
    if enriched == brief:
        return {}
    return {"research_brief": enriched}


def enrich_brief_with_production_context(brief: str, state: AgentState) -> str:
    """Append entity, plan, and temporal context to research brief."""
    parts = [brief]
    resolved = state.get("resolved_entity")
    if resolved:
        parts.append(
            f"\n\nResolved entity: {resolved.entity} ({resolved.entity_type}, "
            f"confidence {resolved.confidence:.0f}%). "
            f"Aliases: {', '.join(resolved.aliases[:5])}."
        )
    plan = state.get("research_plan")
    plan_text = format_plan_for_prompt(plan)
    if plan_text:
        parts.append(f"\n\n{plan_text}")
    laws = state.get("applicable_laws")
    law_text = format_applicable_law_block(laws)
    if law_text:
        parts.append(f"\n\n{law_text}")
    return "\n".join(parts)
