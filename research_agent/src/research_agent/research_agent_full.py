
"""Full Multi-Agent Research System

This module integrates all components of the research system:
- User clarification and scoping
- Research brief generation  
- Multi-agent research coordination
- Final report generation

The system orchestrates the complete research workflow from initial user
input through final report delivery.
"""

from langchain_core.messages import HumanMessage
from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph

# ===== Config =====
from research_agent.config import config as app_config
from research_agent.model_config import (
    astream_with_retry,
    fit_writer_prompt,
    get_chat_model,
    is_rate_limit_error,
)
from research_agent.multi_agent_supervisor import get_supervisor_graph
from research_agent.prompts import final_report_generation_prompt
from research_agent.report_verification import (
    REQUIRED_SECTIONS,
    finalize_report,
    route_after_verify,
    sanitize_report,
    screen_findings_pre_llm,
    verify_report,
)
from research_agent.research_agent_scope import (
    clarify_with_user,
    compact_conversation,
    load_memory,
    reset_turn_context,
    write_research_brief,
)
from research_agent.research_bootstrap import bootstrap_legal_research
from research_agent.retrieval_mode import resolve_retrieval_mode
from research_agent.research_classification import (
    coerce_research_type,
    synthesis_guidance,
)
from research_agent.authority_hierarchy import format_authority_summary
from research_agent.principle_synthesizer import (
    build_principle_synthesis_context,
    format_for_writer_prompt as format_principle_synthesis,
)
from research_agent.retrieval_bridge import (
    run_fetches_batch,
    run_searches_batch,
)
from research_agent.report_sources import (
    build_case_digest,
    build_procedural_timeline_digest,
)
from research_agent.source_enrichment import enrich_retrieved_sources
from research_agent.source_registry import (
    RetrievedSource,
    build_verification_corpus,
    count_fetches,
    filter_citable_sources,
    format_writer_source_registry,
    merge_retrieved_sources,
)
from research_agent.validation.pipeline import (
    extract_evidence_node,
    format_evidence_for_state,
    route_after_coverage,
    run_pre_write_validation,
)
from research_agent.production_nodes import (
    align_and_validate_sources_node,
    enrich_research_brief_context,
    generate_research_plan_node,
    research_incomplete_node,
    resolve_entities_node,
    resolve_temporal_law_node,
    retrieval_recovery_node,
    route_after_alignment,
)
from research_agent.state_scope import AgentInputState, AgentState
from research_agent.status_stream import (
    astream_with_progress,
    emit_think_step,
    group_end,
    group_start,
)
from research_agent.utils import get_today_str
from typing_extensions import Literal

import asyncio
import contextlib
import logging

_writer_models: dict[str, object] = {}
_tail_model: object | None = None
logger = logging.getLogger(__name__)

_DEEP_TAIL_COMPLETION_PROMPT = """\
You are completing the MISSING tail sections of an Indian legal memorandum.
Do NOT rewrite sections already present. Output ONLY the missing section(s)
listed below, using the exact ## headings shown.

Missing sections: {missing_sections}

Research brief:
{brief}

Source registry (cite with [Label:n] only):
{source_registry}

Existing memorandum (for context — do not duplicate):
{existing}

Rules:
- Never emit [VERIFIED], [SNIPPET], [ESTABLISHED], [LIKELY], [UNCERTAIN], or [NOT FOUND].
- Keep each missing section substantive but concise.
- End with ## Disclaimer if missing: state this is AI-assisted legal research, not legal advice.
"""


def _get_writer_model(role: str | None = None):
    role = (role or "writer").strip() or "writer"
    model = _writer_models.get(role)
    if model is None:
        model = get_chat_model(role, max_tokens=app_config.DEEP_WRITER_MAX_TOKENS)
        _writer_models[role] = model
    return model


def _get_tail_model():
    """Fast/cheap model for missing-section tail completion (not mistral-large)."""
    global _tail_model
    if _tail_model is None:
        role = (app_config.DEEP_TAIL_MODEL_ROLE or "fast").strip() or "fast"
        _tail_model = get_chat_model(role, max_tokens=app_config.DEEP_TAIL_MAX_TOKENS)
    return _tail_model

# ===== FINAL REPORT GENERATION =====


def _latest_user_query(state: AgentState) -> str:
    for message in reversed(state.get("messages", []) or []):
        if getattr(message, "type", None) == "human":
            return str(getattr(message, "content", "") or "")
    return ""


def _collect_sources(state: AgentState) -> list[RetrievedSource]:
    """Prefer turn sources; on isolate never read session-accumulated pool."""
    if state.get("isolate_turn"):
        return _collect_turn_sources(state)
    turn = _collect_turn_sources(state)
    if turn:
        return turn
    sources: list[RetrievedSource] = []
    for item in state.get("retrieved_sources") or []:
        sources.append(item if isinstance(item, RetrievedSource) else RetrievedSource(**item))
    return sources


def _collect_turn_sources(state: AgentState) -> list[RetrievedSource]:
    return [
        item if isinstance(item, RetrievedSource) else RetrievedSource(**item)
        for item in (state.get("turn_retrieved_sources") or [])
    ]


def _delivery_sources(state: AgentState) -> list[RetrievedSource]:
    """Return per-turn sources only — never fall back to session-wide retrieved_sources."""
    return _collect_turn_sources(state)


def _trim_findings(findings: str, char_budget: int) -> str:
    if len(findings) <= char_budget:
        return findings
    return (
        findings[:char_budget]
        + "\n\n[Findings truncated — cite ONLY from the Permitted Source Registry below.]"
    )


def _draft_looks_complete(content: str) -> bool:
    """Heuristic: did the writer finish the memo, or was the stream cut off?

    A well-formed deep memo always ends with the mandatory Disclaimer
    ("...not legal advice...") and the Suggested Follow-up Queries section. When
    the writer stream is truncated (e.g. the model stops mid-table after
    "Key Statutes & Authorities"), neither marker is present, so the draft should
    be regenerated with a lighter prompt rather than shipped as-is.
    """
    if not content:
        return False
    low = content.lower()
    has_closing = ("not legal advice" in low) or ("suggested follow-up" in low)
    return has_closing and len(content) >= 1500


def _missing_deep_sections(content: str) -> list[str]:
    """Return mandatory deep-memo sections absent from the draft."""
    low = (content or "").lower()
    missing = [s for s in REQUIRED_SECTIONS if s.lower() not in low]
    if "not legal advice" not in low:
        missing.append("Disclaimer")
    return missing


async def _stream_writer_prompt(
    prompt: str,
    *,
    max_tokens: int | None = None,
    timeout: float = 45.0,
    config: RunnableConfig | None = None,
) -> str:
    """Single bounded tail call on the fast model (low TPM vs mistral-large)."""
    cap = max_tokens if max_tokens is not None else app_config.DEEP_TAIL_MAX_TOKENS
    model = _get_tail_model().bind(max_tokens=cap)
    parts: list[str] = []

    async def _do_stream() -> None:
        async for chunk in astream_with_retry(
            model,
            [HumanMessage(content=prompt)],
            config=config,
            max_retries=2,
        ):
            part = str(getattr(chunk, "content", "") or "")
            if part:
                parts.append(part)

    try:
        await asyncio.wait_for(_do_stream(), timeout=timeout)
    except asyncio.TimeoutError:
        logger.warning(
            "[_stream_writer_prompt] timed out after %.0fs — returning partial tail",
            timeout,
        )
    return "".join(parts).strip()


async def _complete_missing_deep_tail_sections(
    content: str,
    missing: list[str],
    *,
    brief: str,
    source_registry: str,
    config: RunnableConfig,
) -> str:
    """One fast-model pass to append missing tail sections only."""
    if not missing or not app_config.DEEP_TAIL_COMPLETION_ENABLED:
        return content
    prompt = _DEEP_TAIL_COMPLETION_PROMPT.format(
        missing_sections=", ".join(missing),
        brief=brief[:1_500],
        source_registry=source_registry[:3_000],
        existing=content[-5_000:],
    )
    tail = await _stream_writer_prompt(prompt, config=config, timeout=45.0)
    if not tail:
        return content
    return f"{content.rstrip()}\n\n{tail.strip()}"

# ===== BOOTSTRAP RESEARCH (deterministic, no LLM) =====


async def bootstrap_research(state: AgentState, config: RunnableConfig):
    """Pre-fetch primary sources via retrieval MCP before the LLM supervisor runs."""
    user_query = ""
    for message in reversed(state.get("messages", []) or []):
        if getattr(message, "type", None) == "human":
            user_query = str(getattr(message, "content", "") or "")
            break

    brief = state.get("research_brief") or ""
    retrieval_mode = state.get("retrieval_mode") or resolve_retrieval_mode(
        brief, user_query
    )
    note, raw, sources = await asyncio.to_thread(
        bootstrap_legal_research, brief, user_query, retrieval_mode
    )
    if not note:
        return {}

    return {
        "notes": [note],
        "raw_notes": [raw],
        "retrieved_sources": sources,
        "turn_retrieved_sources": sources,
        "turn_notes": note,
        # Bootstrap counts as one retrieval round; the supervisor overwrites this
        # with its iteration count when it runs (last-writer-wins plain int).
        "retrieval_round_count": 1,
    }


def route_after_bootstrap(
    state: AgentState,
) -> Literal["supervisor_subgraph", "enrich_sources"]:
    """Skip the LLM supervisor when fast mode has enough fetched primary sources."""
    mode = state.get("retrieval_mode", 3)
    if mode == 2:
        return "enrich_sources"
    if not app_config.DEEP_FAST_RESEARCH_MODE:
        return "supervisor_subgraph"
    sources = _collect_sources(state)
    _, primary_fetches = count_fetches(sources)
    if primary_fetches >= app_config.DEEP_BOOTSTRAP_MIN_TARGET_FETCHES:
        return "enrich_sources"
    return "supervisor_subgraph"


def route_after_deep_brief(
    state: AgentState,
) -> Literal["enrich_research_brief_context", "final_report_generation"]:
    """MODE 1 skips retrieval — go directly to the writer."""
    brief = state.get("research_brief") or ""
    mode = state.get("retrieval_mode") or resolve_retrieval_mode(
        brief, _latest_user_query(state)
    )
    if mode == 1:
        return "final_report_generation"
    return "enrich_research_brief_context"


async def run_supervisor_subgraph(state: AgentState, config: RunnableConfig) -> dict:
    """Run the multi-agent supervisor with live progress forwarded to the UI."""
    group_start("analyze", "Analyzing findings", "analyze")
    emit_think_step("analyze", "Coordinating multi-agent research")

    turn_sources = _collect_turn_sources(state)

    supervisor_input = {
        "supervisor_messages": list(state.get("supervisor_messages") or []),
        "research_brief": state.get("research_brief") or "",
        "notes": list(state.get("notes") or []),
        "research_iterations": state.get("research_iterations", 0) or 0,
        "raw_notes": list(state.get("raw_notes") or []),
        "retrieved_sources": turn_sources,
    }

    result = await astream_with_progress(get_supervisor_graph(), supervisor_input, config=config)

    group_end("analyze", "Analysis complete")

    update: dict = {}
    for key in (
        "supervisor_messages",
        "notes",
        "raw_notes",
        "retrieved_sources",
        "research_iterations",
        "research_brief",
    ):
        if key in result and result[key] is not None:
            update[key] = result[key]

    # The supervisor's AgentState has no retrieval_round_count field, so its
    # round count arrives as research_iterations and must be mapped explicitly.
    rounds = int(result.get("research_iterations") or 0)
    if rounds:
        update["retrieval_round_count"] = rounds

    if result.get("retrieved_sources"):
        update["turn_retrieved_sources"] = merge_retrieved_sources(
            turn_sources,
            list(result.get("retrieved_sources") or []),
        )
    return update


# ===== SOURCE ENRICHMENT (re-fetch snippets + targeted searches) =====


async def enrich_sources(state: AgentState, config: RunnableConfig):
    """Re-fetch snippet sources and run targeted BNS/chargesheet/procedural searches."""
    sources = _delivery_sources(state)
    if not sources:
        return {}

    user_query = ""
    for message in reversed(state.get("messages", []) or []):
        if getattr(message, "type", None) == "human":
            user_query = str(getattr(message, "content", "") or "")
            break

    enriched, note = await asyncio.to_thread(
        enrich_retrieved_sources,
        sources,
        research_brief=state.get("research_brief") or "",
        user_query=user_query,
    )
    update: dict = {"retrieved_sources": enriched, "turn_retrieved_sources": enriched}
    if note:
        # Only this turn's enrichment note — never rebuild from session-accumulated notes.
        prior_turn = (state.get("turn_notes") or "").strip()
        turn_notes = f"{prior_turn}\n\n{note}".strip() if prior_turn else note
        update["notes"] = [note]
        update["turn_notes"] = turn_notes
    return update


# ===== SOURCE VALIDATION (Phases 1 + 4 + 6) =====


async def validate_and_score_sources(state: AgentState, config: RunnableConfig):
    """Validate and score retrieved sources before report generation.

    Deep research orders sources by authority + recency (Statute → SC → HC, newest
    first) so the assigned [n] citation indices lead with the strongest authority.
    """
    emit_think_step("analyze", "Validating and ranking sources…")
    return await asyncio.to_thread(
        lambda: run_pre_write_validation(state, rank_sources=True)
    )


def _run_gap_research_batch(queries: list[str]) -> tuple[list[RetrievedSource], list[str]]:
    """Search and fetch gap-fill sources concurrently."""
    gap_queries = queries[:2]
    if not gap_queries:
        return [], []

    search_results = run_searches_batch(
        [(query, app_config.DEEP_BOOTSTRAP_RESULTS_PER_QUERY) for query in gap_queries]
    )

    fetch_urls: list[str] = []
    seen: set[str] = set()
    for result in search_results:
        if isinstance(result, Exception):
            continue
        _, sources = result
        for src in sources[:2]:
            url = src.url or ""
            if url and url not in seen:
                seen.add(url)
                fetch_urls.append(url)

    new_sources: list[RetrievedSource] = []
    raw_notes: list[str] = []
    if fetch_urls:
        fetch_results = run_fetches_batch(fetch_urls)
        for result in fetch_results:
            if isinstance(result, Exception):
                continue
            _, fetched = result
            if fetched:
                new_sources.append(fetched)
                raw_notes.append(f"Gap research fetch: {fetched.title}")

    return new_sources, raw_notes


async def targeted_gap_research(state: AgentState, config: RunnableConfig):
    """Run targeted searches to fill coverage gaps."""
    queries = state.get("coverage_gap_queries") or []
    if not queries:
        return {"gap_research_retries": state.get("gap_research_retries", 0) + 1}

    new_sources, raw_notes = await asyncio.to_thread(_run_gap_research_batch, queries)

    update: dict = {
        "gap_research_retries": state.get("gap_research_retries", 0) + 1,
        "coverage_gap_queries": [],
    }
    if new_sources:
        update["retrieved_sources"] = new_sources
        update["turn_retrieved_sources"] = merge_retrieved_sources(
            _collect_turn_sources(state),
            new_sources,
        )
    if raw_notes:
        update["raw_notes"] = raw_notes
    return update


async def extract_evidence(state: AgentState, config: RunnableConfig):
    """Build evidence pack from validated sources."""
    emit_think_step("analyze", "Extracting evidence from sources…")
    return await asyncio.to_thread(extract_evidence_node, state)


# ===== FINAL REPORT GENERATION =====


async def _invoke_writer(
    prompt: str,
    *,
    findings: str,
    safe_max_tokens: int | None,
    model_role: str = "writer",
) -> str:
    """Call the writer LLM with timeout, truncation retry, and rate-limit backoff."""
    timeout_s = float(getattr(app_config, "DEEP_WRITER_TIMEOUT_SECONDS", 240) or 240)
    writer_findings_budget = app_config.DEEP_WRITER_FINDINGS_CHAR_BUDGET
    tail_cap = min(3072, app_config.DEEP_WRITER_MAX_TOKENS)
    # (findings_char_budget, max_tokens, max_retries)
    attempts: list[tuple[int, int | None, int]] = [
        (writer_findings_budget, safe_max_tokens, 6),
        (min(32_000, writer_findings_budget), safe_max_tokens, 4),
        (min(20_000, writer_findings_budget), tail_cap, 3),
    ]
    last_exc: Exception | None = None
    best_content = ""

    async def _writer_heartbeat() -> None:
        """Pulse progress while Mistral buffers a long memo (can take 2-4 min)."""
        elapsed = 0
        while True:
            await asyncio.sleep(25)
            elapsed += 25
            emit_think_step(
                "write",
                f"Writing memorandum… ({elapsed // 60}m {elapsed % 60}s)",
            )

    for idx, (char_budget, max_tokens, retries) in enumerate(attempts):
        candidate_prompt = prompt
        if idx > 0:
            trimmed = _trim_findings(findings, char_budget)
            candidate_prompt = prompt.replace(findings, trimmed, 1)

        bound_model = (
            _get_writer_model(model_role).bind(max_tokens=max_tokens)
            if max_tokens is not None
            else _get_writer_model(model_role)
        )
        heartbeat = asyncio.create_task(_writer_heartbeat())
        try:
            content_parts: list[str] = []

            async def _do_stream() -> None:
                async for chunk in astream_with_retry(
                    bound_model,
                    [HumanMessage(content=candidate_prompt)],
                    max_retries=retries,
                ):
                    part = str(getattr(chunk, "content", "") or "")
                    if part:
                        content_parts.append(part)

            try:
                await asyncio.wait_for(_do_stream(), timeout=timeout_s)
            except asyncio.TimeoutError:
                logger.warning(
                    "[_invoke_writer] writer timed out after %.0fs on attempt %d",
                    timeout_s,
                    idx + 1,
                )
                partial = "".join(content_parts).strip()
                if partial and len(partial) > len(best_content):
                    best_content = partial
                if idx < len(attempts) - 1:
                    emit_think_step(
                        "write",
                        "Writer timed out — retrying with lighter prompt…",
                    )
                    continue
                break

            content = "".join(content_parts).strip()
            if content:
                if _draft_looks_complete(content):
                    return content
                if len(content) > len(best_content):
                    best_content = content
                if idx < len(attempts) - 1:
                    emit_think_step(
                        "write",
                        "Draft ended early — retrying with a lighter prompt…",
                    )
                    continue
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            if is_rate_limit_error(exc) and idx < len(attempts) - 1:
                wait = min(20.0 * (idx + 1), 35.0)
                emit_think_step("write", "Rate limited — waiting before retry…")
                await asyncio.sleep(wait)
                continue
            raise
        finally:
            heartbeat.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await heartbeat

    if best_content:
        return best_content
    if last_exc is not None:
        raise last_exc
    raise RuntimeError("Writer returned empty content after all attempts.")


async def final_report_generation(state: AgentState, config: RunnableConfig):
    """Final report generation node.

    Drafts the memorandum from the research findings. On a revision pass it
    incorporates the verification reviewer's feedback. Delivery + persistence
    happen in ``finalize_report`` (after verification), so this node only
    produces the draft.
    """
    # Prefer per-turn notes; never feed session-accumulated notes after isolation
    # or when the turn notes field is the authoritative findings channel.
    turn_notes = (state.get("turn_notes") or "").strip()
    if turn_notes:
        findings_text = turn_notes
        notes_text = turn_notes
    else:
        findings_text = ""
        notes_text = ""
    sources = filter_citable_sources(_delivery_sources(state))
    # Domain-filter before writer registry — never show sticky Court-Fees / finance
    # contaminants as permitted citations for an unrelated memo topic.
    from research_agent.citation_domain import filter_sources_by_citation_domain

    user_q = ""
    for msg in reversed(state.get("messages") or []):
        if isinstance(msg, HumanMessage) and getattr(msg, "content", None):
            user_q = str(msg.content)
            break
    if not user_q:
        user_q = state.get("research_brief") or ""
    sources = filter_sources_by_citation_domain(user_q, sources)
    if not findings_text.strip() and sources:
        findings_text = build_verification_corpus(
            [], [], sources
        )
    findings = _trim_findings(
        findings_text, app_config.DEEP_WRITER_FINDINGS_CHAR_BUDGET
    )
    source_registry = format_writer_source_registry(sources)
    case_digest = build_case_digest(sources)
    timeline_digest = build_procedural_timeline_digest(
        sources, state.get("research_brief") or ""
    )

    # On a revise pass, feed the reviewer's required fixes back to the writer.
    verification = state.get("verification")
    if verification is not None and verification.required_fixes:
        verification_feedback = verification.required_fixes
    else:
        verification_feedback = "This is the first draft - no reviewer feedback yet."

    # Phase 7 — compute type-specific synthesis guidance, SC principle synthesis,
    # and authority mix summary to inject into the writer prompt.
    research_type_value = state.get("research_type")
    synthesis_guidance_text = (
        synthesis_guidance(coerce_research_type(research_type_value))
        if research_type_value
        else "Standard legal research — apply IRAC analysis."
    )
    principle_ctx = build_principle_synthesis_context(
        state.get("research_brief") or "", notes_text
    )
    principle_synthesis_text = format_principle_synthesis(principle_ctx)
    authority_summary_text = format_authority_summary(sources)

    final_report_prompt = final_report_generation_prompt.format(
        research_brief=state.get("research_brief", ""),
        findings=findings,
        source_registry=source_registry,
        case_digest=case_digest,
        timeline_digest=timeline_digest,
        evidence_pack=format_evidence_for_state(state),
        date=get_today_str(),
        verification_feedback=verification_feedback,
        synthesis_guidance=synthesis_guidance_text,
        principle_synthesis=principle_synthesis_text,
        authority_summary=authority_summary_text,
    )

    final_report_prompt, safe_max_tokens = fit_writer_prompt(
        final_report_prompt,
        findings=findings,
        trim_findings=_trim_findings,
        requested_max_tokens=app_config.DEEP_WRITER_MAX_TOKENS,
        min_completion_tokens=app_config.DEEP_MIN_WRITER_COMPLETION_TOKENS,
    )

    early_check = screen_findings_pre_llm(findings, sources)
    if early_check.get("hallucination_risks"):
        final_report_prompt += (
            "\n\nEARLY VERIFICATION FLAGS (address cautiously in the memo):\n"
            + "\n".join(
                f"- [{r['risk_level']}] {r['statement']}: {r['suggestion']}"
                for r in early_check["hallucination_risks"][:8]
            )
        )

    is_revision = (
        verification is not None
        and bool(verification.required_fixes)
    )
    if is_revision:
        group_start("write", "Revising legal memorandum", "write")
        emit_think_step("write", "Applying verification feedback")
    else:
        group_start("write", "Writing legal memorandum", "write")
        emit_think_step("write", f"Structuring memo from {len(sources)} sources")

    try:
        writer_role = state.get("answer_model_role") or "writer"
        content = await _invoke_writer(
            final_report_prompt,
            findings=findings,
            safe_max_tokens=safe_max_tokens,
            model_role=writer_role,
        )
        missing = _missing_deep_sections(content)
        if missing and content and state.get("retrieval_mode", 3) != 1:
            emit_think_step(
                "write",
                f"Completing missing sections: {', '.join(missing[:4])}",
            )
            content = await _complete_missing_deep_tail_sections(
                content,
                missing,
                brief=state.get("research_brief") or "",
                source_registry=source_registry,
                config=config,
            )
    except Exception as e:  # noqa: BLE001 - degrade gracefully; verification will flag/caveat it
        if is_rate_limit_error(e):
            content = (
                "# Legal Research Memorandum\n\n"
                "**Mistral API rate limit reached.** The research sources were "
                "retrieved successfully, but the memorandum could not be written "
                "after several retries.\n\n"
                "Please wait 1–2 minutes and submit the same query again — your "
                "session may continue from cached research. "
                "No legal conclusions should be drawn from this message."
            )
        else:
            content = (
                "# Legal Research Memorandum\n\n"
                f"The memorandum could not be generated due to an error: {e}. "
                "Please retry. No legal conclusions should be drawn from this message."
            )

    # Keep the write group open until finalize_report streams the delivered memo.
    return {"final_report": content, "early_verification": early_check}

# ===== GRAPH CONSTRUCTION =====
# Build the overall workflow
deep_researcher_builder = StateGraph(AgentState, input_schema=AgentInputState)

# Add workflow nodes
deep_researcher_builder.add_node("load_memory", load_memory)
deep_researcher_builder.add_node("compact_conversation", compact_conversation)
deep_researcher_builder.add_node("reset_turn_context", reset_turn_context)
deep_researcher_builder.add_node("clarify_with_user", clarify_with_user)
deep_researcher_builder.add_node("resolve_entities", resolve_entities_node)
deep_researcher_builder.add_node("resolve_temporal_law", resolve_temporal_law_node)
deep_researcher_builder.add_node("generate_research_plan", generate_research_plan_node)
deep_researcher_builder.add_node("write_research_brief", write_research_brief)
deep_researcher_builder.add_node("enrich_research_brief_context", enrich_research_brief_context)
deep_researcher_builder.add_node("bootstrap_research", bootstrap_research)
deep_researcher_builder.add_node("supervisor_subgraph", run_supervisor_subgraph)
deep_researcher_builder.add_node("enrich_sources", enrich_sources)
deep_researcher_builder.add_node("align_and_validate_sources", align_and_validate_sources_node)
deep_researcher_builder.add_node("retrieval_recovery", retrieval_recovery_node)
deep_researcher_builder.add_node("research_incomplete", research_incomplete_node)
deep_researcher_builder.add_node("validate_and_score_sources", validate_and_score_sources)
deep_researcher_builder.add_node("targeted_gap_research", targeted_gap_research)
deep_researcher_builder.add_node("extract_evidence", extract_evidence)
deep_researcher_builder.add_node("final_report_generation", final_report_generation)
deep_researcher_builder.add_node("verify_report", verify_report)
deep_researcher_builder.add_node("sanitize_report", sanitize_report)
deep_researcher_builder.add_node("finalize_report", finalize_report)

# Add workflow edges
# START -> load_memory (inject long-term + conversation memory, persist turn)
# -> clarify_with_user -> write_research_brief -> supervisor -> draft report
# -> verify_report -> (revise via final_report_generation | finalize_report) -> END.
deep_researcher_builder.add_edge(START, "reset_turn_context")
deep_researcher_builder.add_edge("reset_turn_context", "load_memory")
deep_researcher_builder.add_edge("load_memory", "compact_conversation")
deep_researcher_builder.add_edge("compact_conversation", "clarify_with_user")
deep_researcher_builder.add_edge("resolve_entities", "resolve_temporal_law")
deep_researcher_builder.add_edge("resolve_temporal_law", "generate_research_plan")
deep_researcher_builder.add_edge("generate_research_plan", "write_research_brief")
deep_researcher_builder.add_conditional_edges(
    "write_research_brief",
    route_after_deep_brief,
    {
        "enrich_research_brief_context": "enrich_research_brief_context",
        "final_report_generation": "final_report_generation",
    },
)
deep_researcher_builder.add_edge("enrich_research_brief_context", "bootstrap_research")
deep_researcher_builder.add_conditional_edges(
    "bootstrap_research",
    route_after_bootstrap,
    {
        "supervisor_subgraph": "supervisor_subgraph",
        "enrich_sources": "enrich_sources",
    },
)
deep_researcher_builder.add_edge("supervisor_subgraph", "enrich_sources")
deep_researcher_builder.add_edge("enrich_sources", "align_and_validate_sources")
deep_researcher_builder.add_conditional_edges(
    "align_and_validate_sources",
    route_after_alignment,
    {
        "retrieval_recovery": "retrieval_recovery",
        "research_incomplete": "research_incomplete",
        "proceed": "validate_and_score_sources",
    },
)
deep_researcher_builder.add_edge("retrieval_recovery", "align_and_validate_sources")
deep_researcher_builder.add_edge("research_incomplete", END)
deep_researcher_builder.add_conditional_edges(
    "validate_and_score_sources",
    route_after_coverage,
    {
        "targeted_gap_research": "targeted_gap_research",
        "extract_evidence": "extract_evidence",
    },
)
deep_researcher_builder.add_edge("targeted_gap_research", "validate_and_score_sources")
deep_researcher_builder.add_edge("extract_evidence", "final_report_generation")
deep_researcher_builder.add_edge("final_report_generation", "verify_report")
deep_researcher_builder.add_conditional_edges(
    "verify_report",
    route_after_verify,
    {
        "final_report_generation": "final_report_generation",
        "sanitize_report": "sanitize_report",
    },
)
deep_researcher_builder.add_edge("sanitize_report", "finalize_report")
deep_researcher_builder.add_edge("finalize_report", END)

