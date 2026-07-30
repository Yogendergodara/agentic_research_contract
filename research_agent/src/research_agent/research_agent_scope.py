"""User Clarification and Research Brief Generation.

This module implements the scoping phase of the research workflow, where we:
1. Assess if the user's request needs clarification
2. Generate a detailed research brief from the conversation

The workflow uses structured output to make deterministic decisions about
whether sufficient context exists to proceed with research.
"""

import logging
import re

from langchain_core.messages import (
    AIMessage,
    HumanMessage,
    RemoveMessage,
    SystemMessage,
    get_buffer_string,
)
from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command
from typing import Optional
from typing_extensions import Literal, TypedDict

from research_agent.config import config as app_config
from research_agent.memory_namespace import apply_config_namespace
from research_agent.memory_backend import format_hits, get_memory_backend
from research_agent.memory_tools import (
    RECALL_EXCLUDE_RECENT,
    build_session_context,
    compact_conversation,
    get_session_id,
    load_memory_prompt,
    recall_older_session_turns,
    record_transcript,
)
from research_agent.platform_session_bridge import (
    format_platform_session_context,
    get_platform_session,
    platform_owns_session,
)
from research_agent.postgres_memory_reader import (
    fetch_semantic_facts_sync,
    format_matter_history_for_prompt,
    format_semantic_facts_for_prompt,
)
from research_agent.model_config import apply_structured_output, get_chat_model, invoke_with_retry
from research_agent.retrieval_bridge import set_request_context
from research_agent.prompts import (
    suggest_directions_prompt,
    transform_messages_into_research_topic_prompt,
    transform_messages_into_normal_research_topic_prompt,
)
from research_agent.state_scope import (
    AgentInputState,
    AgentState,
    ResearchQuestion,
    SuggestDirections,
)
from research_agent.status_stream import (
    emit_think_step,
    group_end,
    group_start,
)
from research_agent.production_nodes import resolve_entities_node
from research_agent.brief_isolation import (
    append_myth_correction_to_brief,
    append_persona_to_brief,
    append_topic_isolation_to_brief,
)
from research_agent.topic_validation import enforce_new_topic_brief
from research_agent.retrieval_mode import resolve_retrieval_mode
from research_agent.utils import get_today_str

# Configure logger
logger = logging.getLogger(__name__)

# Marker prefix identifying the memory block this node injects, so stale blocks
# can be removed (deduped) on subsequent turns instead of accumulating.
MEMORY_BLOCK_PREFIX = "## Persistent memory (for your awareness)"

# Valid research modes
VALID_RESEARCH_MODES = {"normal", "deep"}

# ===== STRUCTURED OUTPUT SCHEMAS =====

class NormalResearchBrief(TypedDict):
    """Brief for normal/quick research mode (3-6 sentences)."""
    research_brief: str


class DeepResearchBrief(TypedDict):
    """Brief for deep research mode (comprehensive, multi-section)."""
    research_brief: str


# ===== CONFIGURATION =====

# Lazily initialized — deferred until first use so the module can be imported
# without OPENAI_API_KEY present at container startup.
_model = None


def _get_model():
    global _model
    if _model is None:
        # Scoping, clarification, and brief generation use
        # .with_structured_output() and need a model that reliably returns
        # strict JSON. The small model on NVIDIA fails this (empty/non-JSON →
        # "expected value at line 1 column 1"), so this stays on the large
        # reasoning model.
        _model = get_chat_model("reasoning", temperature=0.01)
    return _model


# FIXED: Added missing pipe before closing paren in night pattern
_GREETING_PATTERN = re.compile(
    r"^\s*(?:"
    r"hi(?:\s+there)?|"
    r"hello(?:\s+there)?|"
    r"hey(?:\s+there)?|"
    r"howdy|"
    r"good\s+(?:morning|afternoon|evening|night|day)|"
    r"what(?:'s|\s+is)\s+up|"
    r"how\s+are\s+you(?:\s+doing)?|"
    r"how\s+do\s+you\s+do|"
    r"thanks?(?:\s+you)?|"
    r"thank\s+you|"
    r"bye|"
    r"goodbye|"
    r"see\s+ya|"
    r"g(?:ood)?\s*night|"  # FIXED: Added pipe here
    r")"
    r"(?:\s*[!?.…]+)?\s*$",
    re.IGNORECASE,
)

_META_PATTERN = re.compile(
    r"^\s*(?:"
    r"who\s+are\s+you|"
    r"what\s+are\s+you|"
    r"what\s+can\s+you\s+do|"
    r"what\s+do\s+you\s+do"
    r")(?:\s+[!?.…]+)?\s*$",
    re.IGNORECASE,
)

_DEFAULT_GREETING_REPLY = (
    "Hello! I'm your Indian legal research assistant. "
    "I can help you research statutes, case law, legal procedures, and draft memos. "
    "What legal question would you like me to research?"
)


def _latest_user_text(state: AgentState) -> str:
    """Extract the most recent user message from state."""
    for msg in reversed(state.get("messages", [])):
        if isinstance(msg, HumanMessage) and isinstance(msg.content, str):
            return msg.content.strip()
    return ""


_NUMBERED_DIRECTION_LINE_RE = re.compile(
    r"^\s*([1-4])\s*[\.\)\:]\s+(.+?)\s*$",
    re.MULTILINE,
)
_LEGAL_PROVISION_QUERY_RE = re.compile(
    r"\b(?:section|article|s\.?|art\.?)\s*\d+[A-Za-z]?\b|"
    r"\b(?:ipc|bns|bnss|bsa|crpc|cpc|evidence\s+act|contract\s+act|"
    r"constitution|nda|non[- ]?compete)\b",
    re.IGNORECASE,
)


def _prior_assistant_text(state: AgentState) -> str:
    for msg in reversed(state.get("messages", [])):
        if isinstance(msg, AIMessage) and isinstance(msg.content, str) and msg.content.strip():
            return msg.content.strip()
    return ""


def _directions_from_state(state: AgentState) -> list[str]:
    stored = state.get("research_directions") or []
    if isinstance(stored, list) and stored:
        return [str(d).strip() for d in stored if str(d).strip()]
    prior = _prior_assistant_text(state)
    if not prior:
        return []
    return [m.group(2).strip() for m in _NUMBERED_DIRECTION_LINE_RE.finditer(prior) if m.group(2).strip()]


def _resolve_selected_direction(query: str, directions: list[str]) -> str | None:
    """Map picker reply / pasted direction text onto a concrete research focus."""
    from research_agent.topic_validation import parse_direction_selection_index

    if not directions:
        return None
    idx = parse_direction_selection_index(query)
    if idx is not None and idx < len(directions):
        return directions[idx]
    q = (query or "").strip().lower().rstrip(":")
    if not q:
        return None
    for direction in directions:
        d = direction.strip().lower().rstrip(":")
        if not d:
            continue
        if q == d or q in d or d in q:
            return direction.strip()
        # Prefix match on first ~40 chars (user often pastes the direction title)
        if len(q) >= 20 and (d.startswith(q[:40]) or q.startswith(d[:40])):
            return direction.strip()
    return None


def _looks_like_legal_provision_query(text: str) -> bool:
    return bool(_LEGAL_PROVISION_QUERY_RE.search(text or ""))


def _normalize_persona(persona: str) -> str:
    p = (persona or "").strip().lower()
    valid = {"judge", "lawyer", "layperson", "law_student", "regulator"}
    return p if p in valid else ""


def _persona_update(response: SuggestDirections, state: AgentState) -> str:
    detected = _normalize_persona(getattr(response, "persona", "") or "")
    if detected:
        return detected
    return _normalize_persona(state.get("active_persona") or "")

def _is_greeting_or_meta(text: str) -> bool:
    """Check if text is a greeting or meta question."""
    if not text:
        return False
    return bool(_GREETING_PATTERN.match(text) or _META_PATTERN.match(text))


_REGULATOR_SCOPE_RE = re.compile(
    r"\b(rbi|reserve\s+bank|sebi|cci|competition\s+commission|gst|irdai|mca|"
    r"ministry|government|supreme\s+court|high\s+court|tribunal)\b",
    re.IGNORECASE,
)
_REGULATORY_RATE_SCOPE_RE = re.compile(
    r"\b(crr|slr|repo\s+rate|mclr|gst\s+rate|tds|fdi|solvency|threshold|"
    r"cash\s+reserve|statutory\s+liquidity|turnover\s+limit|penalty|compliance)\b",
    re.IGNORECASE,
)
_MIXED_LEGAL_RE = re.compile(
    # Require explicit legal-evaluation phrasing. Bare advisory verbs like
    # "fired", "sue", "file a case" were too broad and caused every employment
    # follow-up to bypass suggest_directions (RULE -2 over-triggering).
    r"\b(is\s+(?:that|this|it)\s+legal|"
    r"can\s+(?:they|he|she|my|the)\s+legally|"
    r"legal\s+(?:right|remedy|action|consequence|risk|liability)|"
    r"against\s+the\s+law|"
    r"violates?\s+(?:the\s+)?law|"
    r"legally\s+(?:valid|invalid|binding|enforceable|permitted|required))\b",
    re.IGNORECASE,
)


def _is_regulatory_in_scope(query: str) -> bool:
    """Deterministic pre-check: RBI/SEBI/CCI rate queries must not trigger RULE -2."""
    if not query:
        return False
    text = query.strip()
    if re.search(r"\b(crr|slr|repo\s+rate|mclr)\b", text, re.IGNORECASE):
        return True
    if _REGULATOR_SCOPE_RE.search(text) and _REGULATORY_RATE_SCOPE_RE.search(text):
        return True
    if _REGULATOR_SCOPE_RE.search(text) and re.search(
        r"\b(current|latest|what\s+is|set\s+by|rate|limit|threshold|cap|guideline|circular)\b",
        text,
        re.IGNORECASE,
    ):
        return True
    if _MIXED_LEGAL_RE.search(text):
        return True
    return False


def _validate_research_mode(research_mode: str) -> str:
    """Validate and normalize research mode."""
    normalized = research_mode.lower() if research_mode else "normal"
    if normalized not in VALID_RESEARCH_MODES:
        logger.warning(f"Invalid research_mode: {research_mode}. Defaulting to 'normal'.")
        normalized = "normal"
    return normalized


def _direct_response_command(
    text: str,
    session_id: str,
    config: RunnableConfig,
    *,
    reset_pending: bool = False,
) -> Command:
    """Return a direct response command (no research)."""
    try:
        group_end("scope", "No research needed")
    except Exception:
        pass
    record_transcript(session_id, "assistant", text, config=config)
    update: dict = {
        "messages": [AIMessage(content=text)],
        "final_report": text,
        "research_directions": [],
    }
    if reset_pending:
        update["reset_pending"] = True
        update["isolate_turn"] = True
        update["turn_retrieved_sources"] = []
        update["turn_notes"] = ""
    return Command(goto=END, update=update)

# ===== WORKFLOW NODES =====

def load_memory(state: AgentState, config: RunnableConfig) -> dict:
    """Inject memory at the start of the turn (the QueryEngine.ts / loadMemoryPrompt step).

    Hybrid recall designed for continuous, long conversations without losing
    context (and bounded in size, so it stays fast):
    1. Long-term memory index (MEMORY.md) + cross-session facts relevant to the
       request, via the pluggable memory backend (keyword now, vector-ready).
    2. A rolling per-session summary of older turns + the most recent turns
       verbatim (full transcript stays on disk; injection size is capped).
    3. Other relevant earlier turns retrieved by the query (catches context
       outside the recent window).
    4. Persists the latest message to the transcript and dedupes any stale memory
       block from a prior turn before injecting the fresh one.
    """
    session_id = get_session_id(config)
    tenant_id = (config.get("configurable") or {}).get("tenant_id")
    user_id = (config.get("configurable") or {}).get("user_id")
    role = (config.get("configurable") or {}).get("role")
    auth_token = (config.get("configurable") or {}).get("auth_token")
    apply_config_namespace(config)
    set_request_context(
        tenant_id=tenant_id,
        user_id=user_id,
        role=role,
        auth_token=auth_token,
    )

    # Open the scope progress group the instant the graph starts so the UI shows
    # an active "Understanding your query" step during memory load + scoping
    # instead of the generic placeholder. The brief node closes it on the
    # research path; clarify_with_user closes it on direct-reply paths.
    try:
        group_start("scope", "Understanding your query", "think")
        emit_think_step("scope", "Loading context and memory")
    except Exception as exc:
        logger.debug(f"Status stream unavailable in load_memory: {exc}")

    messages = state.get("messages", [])

    # The latest user message drives retrieval (built BEFORE we record it, so it
    # is not duplicated inside the recalled conversation context).
    latest_user_text = ""
    for msg in reversed(messages):
        if isinstance(msg, HumanMessage) and isinstance(msg.content, str):
            latest_user_text = msg.content
            break

    # Input validation: cap pathologically long input before it drives retrieval
    # / summarization, so a single huge message cannot blow up cost or context.
    if latest_user_text and len(latest_user_text) > app_config.MAX_INPUT_CHARS:
        latest_user_text = latest_user_text[: app_config.MAX_INPUT_CHARS]

    isolate_turn = bool(state.get("isolate_turn")) or bool(state.get("reset_pending"))
    log_context_before_generation = None
    try:
        from research_agent.context_audit import log_context_before_generation as _log_ctx
        from research_agent.topic_validation import (
            prior_user_topic_from_messages,
            should_isolate_turn,
        )

        log_context_before_generation = _log_ctx
        # Prefer isolate_turn already set by reset_turn_context (runs first).
        # Recompute only if somehow unset, using last Human + topic_lock.
        if not isolate_turn:
            isolate_turn = should_isolate_turn(
                latest_user_text,
                prior_user=prior_user_topic_from_messages(messages),
                topic_lock=(state.get("topic_lock") or ""),
                reset_pending=bool(state.get("reset_pending")),
            )
    except Exception:  # noqa: BLE001
        pass

    backend = get_memory_backend()
    configurable = config.get("configurable") or {}
    matter_id = configurable.get("matter_id")
    if not matter_id:
        session_block = get_platform_session() or {}
        matter_id = session_block.get("matter_id") or (session_block.get("matter") or {}).get(
            "matter_id"
        )

    # Track A: on isolated turns, do NOT inject cross-session / matter / long-term
    # memory — that is the primary contamination source for fresh-turn wrong-topic.
    semantic_facts: list = []
    facts_section = ""
    matter_history_hits: list = []
    matter_history_section = ""
    recalled_longterm = "No long-term memories matched this request."
    relevant_older = "None."
    session_ctx = ""

    if not isolate_turn:
        semantic_facts = fetch_semantic_facts_sync(
            tenant_id or "default",
            matter_id,
            latest_user_text,
            max_facts=10,
        )
        facts_section = format_semantic_facts_for_prompt(semantic_facts)

        matter_history_hits = backend.search_matter(
            tenant_id=tenant_id or "default",
            matter_id=matter_id,
            query=latest_user_text,
            exclude_session_id=session_id,
            max_results=5,
        )
        matter_history_section = format_matter_history_for_prompt(matter_history_hits)

        if platform_owns_session():
            memory_index = load_memory_prompt()
            session_block = get_platform_session() or {}
            session_ctx = format_platform_session_context(session_block)
            snippets = (session_block.get("memory_snippets") or "").strip()
            if snippets:
                recalled_longterm = snippets
            else:
                longterm_hits = backend.search_longterm(latest_user_text, k=5) if latest_user_text else []
                recalled_longterm = format_hits(longterm_hits, empty="No long-term memories matched this request.")
            relevant_older = "None."
        else:
            memory_index = load_memory_prompt(config)
            longterm_hits = backend.search_longterm(latest_user_text, k=5) if latest_user_text else []
            recalled_longterm = format_hits(longterm_hits, empty="No long-term memories matched this request.")

            session_ctx = build_session_context(session_id, config=config)
            if session_ctx.strip() and session_ctx != "No recent messages.":
                session_ctx = f"=== CURRENT CONVERSATION ===\n{session_ctx}"

            if latest_user_text:
                relevant_older = recall_older_session_turns(
                    session_id,
                    latest_user_text,
                    exclude_recent=RECALL_EXCLUDE_RECENT,
                )
            else:
                relevant_older = "None."
    else:
        # Minimal index only — no cross-session bleed.
        memory_index = (
            load_memory_prompt()
            if platform_owns_session()
            else load_memory_prompt(config)
        )

    logger.info(
        "memory_loaded session_id=%s matter_id=%s facts_count=%d matter_history_count=%d isolate_turn=%s",
        session_id,
        matter_id,
        len(semantic_facts),
        len(matter_history_hits),
        isolate_turn,
    )

    if log_context_before_generation is not None:
        log_context_before_generation(
            stage="load_memory",
            query=latest_user_text,
            conversation_id=session_id,
            conversation_history=messages,
            extra={
                "isolate_turn": isolate_turn,
                "facts_count": len(semantic_facts),
                "matter_history_count": len(matter_history_hits),
                "reset_pending": bool(state.get("reset_pending")),
            },
        )

    # IMPROVED: Only inject sections that have meaningful content
    memory_sections = [memory_index]

    if (not isolate_turn) and session_ctx.strip() and session_ctx != "No recent messages.":
        if platform_owns_session():
            memory_sections.append(session_ctx)
        else:
            memory_sections.append(
                f"### CURRENT CONVERSATION (last {RECALL_EXCLUDE_RECENT} messages — HIGHEST PRIORITY)\n{session_ctx}"
            )

    if (not isolate_turn) and facts_section.strip():
        memory_sections.append(facts_section)

    if (not isolate_turn) and matter_history_section.strip():
        memory_sections.append(matter_history_section)

    if (
        (not isolate_turn)
        and recalled_longterm.strip()
        and recalled_longterm != "No long-term memories matched this request."
    ):
        memory_sections.append(f"### Recalled long-term facts relevant to this request\n{recalled_longterm}")

    if (not isolate_turn) and relevant_older.strip() and relevant_older != "None.":
        memory_sections.append(f"### Similar earlier messages (ranked by relevance + recency)\n{relevant_older}")

    if isolate_turn:
        memory_sections.append(
            "### TURN ISOLATION ACTIVE\n"
            "Ignore any prior conversation topics, cases, or statutes not present "
            "in the current user message. Answer only the current question."
        )

    memory_block = f"{MEMORY_BLOCK_PREFIX}\n" + "\n\n".join(memory_sections)

    # Now persist the newest message to the transcript (after building context).
    if messages:
        last = messages[-1]
        content = getattr(last, "content", "")
        if isinstance(content, str) and content.strip():
            role = "user" if isinstance(last, HumanMessage) else "assistant"
            record_transcript(session_id, role, content, config=config)

    # Dedupe: drop any stale memory block injected on a previous turn so the
    # context does not accumulate duplicate memory blocks over a long thread.
    removals = [
        RemoveMessage(id=m.id)
        for m in messages
        if isinstance(m, SystemMessage)
        and isinstance(getattr(m, "content", None), str)
        and m.content.startswith(MEMORY_BLOCK_PREFIX)
        and getattr(m, "id", None) is not None
    ]

    return {
        "messages": [*removals, SystemMessage(content=memory_block)],
        "isolate_turn": isolate_turn,
    }


def reset_turn_context(state: AgentState, config: RunnableConfig) -> dict:
    """Clear per-turn accumulators and decide whether this turn must be isolated.

    Runs BEFORE load_memory so isolation sentinels and isolate_turn are set
    before any transcript/memory injection. Compares against the previous Human
    message (not only topic_lock) and default-isolates non-follow-up legal asks.
    """
    from research_agent.source_registry import clear_retrieved_sources_sentinel
    from research_agent.state_scope import NOTES_CLEAR_SENTINEL
    from research_agent.topic_validation import (
        extract_topic_lock,
        prior_user_topic_from_messages,
        should_isolate_turn,
    )

    latest = _latest_user_text(state)
    pending = bool(state.get("reset_pending"))
    prior_user = prior_user_topic_from_messages(state.get("messages") or [])
    prior_lock = (state.get("topic_lock") or "").strip()
    isolate = should_isolate_turn(
        latest,
        prior_user=prior_user,
        topic_lock=prior_lock,
        reset_pending=pending,
    )

    update: dict = {
        "turn_retrieved_sources": [],
        "turn_notes": "",
        "isolate_turn": isolate,
        "topic_lock": extract_topic_lock(latest) if isolate or latest else (state.get("topic_lock") or ""),
    }
    # Always refresh topic_lock from current query when we have a substantive ask
    if latest and not _is_greeting_or_meta(latest):
        lock = extract_topic_lock(latest)
        if lock:
            update["topic_lock"] = lock

    if isolate:
        update["notes"] = [NOTES_CLEAR_SENTINEL]
        update["raw_notes"] = [NOTES_CLEAR_SENTINEL]
        update["retrieved_sources"] = [clear_retrieved_sources_sentinel()]
        update["evidence_pack"] = []

    from research_agent.topic_validation import is_topic_change_signal

    topic_change = is_topic_change_signal(latest)
    if pending and latest and not _is_greeting_or_meta(latest) and not topic_change:
        update["reset_pending"] = False
    elif topic_change:
        update["reset_pending"] = True

    return update


def clarify_with_user(state: AgentState, config: RunnableConfig) -> Command[Literal["resolve_entities", "__end__"]]:
    """Suggest research directions or ask a targeted clarifying question before starting research.

    Four possible actions:
    - direct_response: greeting/meta/off-topic — reply and stop (no research).
    - suggest_directions: present 3-4 research angles for user to choose; graph pauses.
    - ask_clarification: ask ONE missing-fact question; graph pauses.
    - proceed: start research immediately.
    """
    from research_agent.topic_validation import is_topic_change_signal

    session_id = get_session_id(config)
    latest_user_text = _latest_user_text(state)

    # Explicit topic-change / "different legal matter" — acknowledge and set reset_pending
    # so the NEXT substantive turn is isolated. If the message also contains a real
    # legal question beyond the reset signal, fall through to research with isolate_turn.
    if is_topic_change_signal(latest_user_text):
        # Pure reset (greeting + switch signal, no substantive legal ask beyond the signal)
        remainder = re.sub(
            r"(?i)(?:namaste|hello|hi|hey)[,!]?\s*",
            "",
            latest_user_text,
        ).strip()
        pure_reset = bool(
            re.fullmatch(
                r"(?i)(?:i\s+)?(?:need|want|would\s+like)\s+help\s+with\s+a\s+"
                r"different\s+legal\s+matter[.!]?"
                r"|different\s+legal\s+matter[.!]?"
                r"|let'?s\s+talk\s+about\s+something\s+else[.!]?"
                r"|new\s+(?:topic|question|matter)[.!]?"
                r"|something\s+else[.!]?",
                remainder,
            )
            or _is_greeting_or_meta(latest_user_text)
        )
        if pure_reset or len(latest_user_text.split()) <= 14:
            reply = (
                "Understood — we can switch topics. "
                "What new legal question would you like help with?"
            )
            return _direct_response_command(
                reply, session_id, config, reset_pending=True
            )

    if _is_greeting_or_meta(latest_user_text):
        return _direct_response_command(
            _DEFAULT_GREETING_REPLY, session_id, config, reset_pending=True
        )

    # Deterministic: user picked / pasted a research angle → proceed (no LLM gate).
    directions = _directions_from_state(state)
    selected = _resolve_selected_direction(latest_user_text, directions)
    if selected:
        verification = (
            f"Researching: {selected}. Starting legal research on your selected angle now."
        )
        try:
            group_end("scope", "Direction selected — researching")
        except Exception:
            pass
        record_transcript(session_id, "assistant", verification, config=config)
        # Replace the short picker reply with the full direction for the brief writer.
        return Command(
            goto="write_research_brief",
            update={
                "messages": [
                    HumanMessage(content=selected),
                    AIMessage(content=verification),
                ],
                "research_directions": [],
                "isolate_turn": False,
                "reset_pending": False,
            },
        )

    if not app_config.ALLOW_CLARIFICATION:
        return Command(
            goto="resolve_entities",
            update={
                "messages": [AIMessage(content="Proceeding with research based on the information provided.")],
                "research_directions": [],
            },
        )

    research_mode = _validate_research_mode(
        (config.get("configurable") or {}).get("research_mode", "normal")
    )
    if research_mode == "deep":
        return Command(
            goto="resolve_entities",
            update={
                "messages": [
                    AIMessage(
                        content="Starting deep legal research based on your query."
                    )
                ],
                "research_directions": [],
            },
        )

    if _is_regulatory_in_scope(latest_user_text):
        return Command(
            goto="resolve_entities",
            update={
                "messages": [
                    AIMessage(
                        content="Proceeding with regulatory legal research based on your query."
                    )
                ],
                "research_directions": [],
            },
        )

    structured_output_model = apply_structured_output(_get_model(), SuggestDirections)

    # When isolate_turn is set, never feed prior conversation into clarify —
    # that is a primary topic-hijack path for unrelated consecutive questions.
    isolate_turn = bool(state.get("isolate_turn")) or bool(state.get("reset_pending"))
    if isolate_turn and latest_user_text:
        clarify_messages = f"Human: {latest_user_text}"
    else:
        clarify_messages = get_buffer_string(messages=state["messages"])

    try:
        response = structured_output_model.invoke([
            HumanMessage(content=suggest_directions_prompt.format(
                messages=clarify_messages,
                date=get_today_str(),
                current_query=latest_user_text or "(see conversation history)",
            ))
        ])
    except Exception as exc:  # noqa: BLE001
        logger.error("clarify_with_user structured output failed: %s", exc, exc_info=True)
        return Command(
            goto="resolve_entities",
            update={
                "messages": [
                    AIMessage(content="Proceeding with research based on the information provided.")
                ],
                "research_directions": [],
            },
        )

    if response is None or not getattr(response, "action", None):
        return Command(
            goto="resolve_entities",
            update={
                "messages": [
                    AIMessage(content="Proceeding with research based on the information provided.")
                ],
                "research_directions": [],
            },
        )

    if response.action == "direct_response":
        text = (response.direct_response or _DEFAULT_GREETING_REPLY).strip()
        # Model sometimes "clarifies" a clear provision query — force directions instead.
        if _looks_like_legal_provision_query(latest_user_text) and not _is_greeting_or_meta(
            latest_user_text
        ):
            logger.info(
                "clarify_override direct_response→suggest_directions query=%r",
                latest_user_text[:120],
            )
        else:
            return _direct_response_command(text, session_id, config)

    if response.action in ("suggest_directions", "direct_response") and (
        response.action == "suggest_directions"
        or _looks_like_legal_provision_query(latest_user_text)
    ):
        dirs = list(response.research_directions or [])
        if not dirs and _looks_like_legal_provision_query(latest_user_text):
            # Proceed directly when the model gave no angles for a clear provision ask.
            return Command(
                goto="resolve_entities",
                update={
                    "messages": [
                        AIMessage(
                            content="Proceeding with research based on the information provided."
                        )
                    ],
                    "research_directions": [],
                },
            )
        if dirs:
            directions_list = "\n".join(f"{i + 1}. {d}" for i, d in enumerate(dirs))
            ctx = (response.direction_context or "").strip() or (
                "I can research this from these angles. Please select the one that best fits your needs:"
            )
            text = f"{ctx}\n\n{directions_list}"
            try:
                group_end("scope", "Awaiting your selection")
            except Exception:
                pass
            record_transcript(session_id, "assistant", text, config=config)
            return Command(
                goto=END,
                update={
                    "messages": [AIMessage(content=text)],
                    "research_directions": dirs,
                },
            )
        # Empty direction list — research rather than stall.
        return Command(
            goto="resolve_entities",
            update={
                "messages": [
                    AIMessage(
                        content="Proceeding with research based on the information provided."
                    )
                ],
                "research_directions": [],
            },
        )

    if response.action == "ask_clarification":
        # Only offence-date clarifications are valid; provision queries should research.
        if _looks_like_legal_provision_query(latest_user_text):
            return Command(
                goto="resolve_entities",
                update={
                    "messages": [
                        AIMessage(
                            content="Proceeding with research based on the information provided."
                        )
                    ],
                    "research_directions": [],
                },
            )
        try:
            group_end("scope", "Awaiting clarification")
        except Exception:
            pass
        record_transcript(session_id, "assistant", response.clarification_question, config=config)
        return Command(
            goto=END,
            update={
                "messages": [AIMessage(content=response.clarification_question)],
                "research_directions": [],
            },
        )

    # action == "proceed"
    persona = _persona_update(response, state)
    record_transcript(session_id, "assistant", response.verification, config=config)
    return Command(
        goto="write_research_brief",
        update={
            "messages": [AIMessage(content=response.verification)],
            "research_directions": [],
            "active_persona": persona,
        },
    )


def write_research_brief(state: AgentState, config: RunnableConfig) -> dict:
    """Transform the conversation history into a research brief.
    
    Selects the appropriate brief format based on research_mode:
    - "deep": comprehensive multi-section brief with issue decomposition
    - "normal": concise 3–6 sentence brief
    
    Uses structured output to ensure deterministic, machine-readable briefs.
    
    Returns:
        Dict with keys:
        - research_brief: str (the generated brief)
        - supervisor_messages: List[HumanMessage] (for routing to research agent)
    """
    # Get research mode and validate it
    research_mode = _validate_research_mode(
        (config.get("configurable") or {}).get("research_mode", "normal")
    )

    # FIXED: Select correct prompt and schema based on research mode
    if research_mode == "deep":
        brief_prompt = transform_messages_into_research_topic_prompt
        output_schema = DeepResearchBrief
    else:
        brief_prompt = transform_messages_into_normal_research_topic_prompt
        output_schema = NormalResearchBrief

    structured_output_model = apply_structured_output(_get_model(), output_schema)

    # Extract the latest human message so the prompt can focus on the CURRENT
    # query rather than defaulting to a prior session's research topic.
    latest_user_text = _latest_user_text(state)

    # The "scope" group was opened in load_memory; continue emitting into it
    # rather than re-opening (which would reset the step's timer in the UI).
    try:
        emit_think_step("scope", f"Analyzing {research_mode}-mode research request")
    except Exception as e:
        # Status stream might not be available; continue anyway
        logger.debug(f"Status stream not available: {e}")

    # Generate research brief from conversation history
    # Track A: on isolate_turn, feed ONLY the current message — never prior turns.
    isolate_turn = bool(state.get("isolate_turn"))
    if isolate_turn and latest_user_text:
        messages_for_brief = f"Human: {latest_user_text}"
    else:
        messages_for_brief = get_buffer_string(state.get("messages", []))

    try:
        response = invoke_with_retry(
            structured_output_model,
            [
                HumanMessage(
                    content=brief_prompt.format(
                        messages=messages_for_brief,
                        date=get_today_str(),
                        current_query=latest_user_text or "(see conversation history)",
                    )
                )
            ],
        )
    except Exception as e:
        # Fallback: use the latest user message as a minimal brief
        logger.error(f"Brief generation failed: {e}. Using fallback brief.", exc_info=True)
        fallback_brief = f"Research query: {latest_user_text or '(see conversation history)'}"
        
        if research_mode == "deep":
            response = {"research_brief": fallback_brief}
        else:
            response = {"research_brief": fallback_brief}

    brief_text = ""
    if isinstance(response, dict):
        brief_text = str(response.get("research_brief") or "").strip()
    elif response is not None:
        brief_text = str(getattr(response, "research_brief", "") or "").strip()

    if not brief_text:
        brief_text = f"Research query: {latest_user_text or '(see conversation history)'}"
    brief_text = enforce_new_topic_brief(brief_text, latest_user_text)
    brief_text = append_topic_isolation_to_brief(
        brief_text,
        [] if isolate_turn else state.get("messages", []),
        isolate_turn=isolate_turn,
        query=latest_user_text,
    )
    brief_text = append_myth_correction_to_brief(brief_text, latest_user_text)
    persona = _normalize_persona(state.get("active_persona") or "")
    if persona:
        brief_text = append_persona_to_brief(brief_text, persona)
    retrieval_mode = resolve_retrieval_mode(brief_text, latest_user_text)

    try:
        from research_agent.context_audit import log_context_before_generation

        log_context_before_generation(
            stage="write_research_brief",
            query=latest_user_text,
            conversation_id=get_session_id(config),
            conversation_history=state.get("messages", []),
            full_prompt=brief_text,
            extra={"isolate_turn": isolate_turn, "retrieval_mode": retrieval_mode},
        )
    except Exception:  # noqa: BLE001
        pass

    try:
        group_end("scope", "Research brief ready")
    except Exception:
        pass  # Non-fatal if status stream unavailable

    return {
        "research_brief": brief_text,
        "retrieval_mode": retrieval_mode,
        "active_persona": persona,
        "supervisor_messages": [HumanMessage(content=brief_text)],
        "turn_retrieved_sources": [],
        "turn_notes": "",
        "isolate_turn": isolate_turn,
        "topic_lock": state.get("topic_lock") or "",
    }


# ===== GRAPH CONSTRUCTION =====

def build_scope_graph() -> StateGraph:
    """Build the scoping workflow graph.
    
    Returns:
        Compiled StateGraph for the scoping phase.
    """
    # Build the scoping workflow
    deep_researcher_builder = StateGraph(AgentState, input_schema=AgentInputState)

    # Add workflow nodes
    deep_researcher_builder.add_node("load_memory", load_memory)
    deep_researcher_builder.add_node("compact_conversation", compact_conversation)
    deep_researcher_builder.add_node("reset_turn_context", reset_turn_context)
    deep_researcher_builder.add_node("clarify_with_user", clarify_with_user)
    deep_researcher_builder.add_node("resolve_entities", resolve_entities_node)
    deep_researcher_builder.add_node("write_research_brief", write_research_brief)

    # Add workflow edges
    # START -> load_memory (inject memory + persist) -> compact_conversation
    # (summarize if the chat is long) -> clarify_with_user (routes onward)
    deep_researcher_builder.add_edge(START, "reset_turn_context")
    deep_researcher_builder.add_edge("reset_turn_context", "load_memory")
    deep_researcher_builder.add_edge("load_memory", "compact_conversation")
    deep_researcher_builder.add_edge("compact_conversation", "clarify_with_user")
    deep_researcher_builder.add_edge("resolve_entities", "write_research_brief")
    deep_researcher_builder.add_edge("write_research_brief", END)

    # Compile the workflow
    return deep_researcher_builder.compile()


# Lazy-compile the graph on first use
_scope_research = None


def get_scope_graph():
    """Get the compiled scoping graph (lazy initialization)."""
    global _scope_research
    if _scope_research is None:
        _scope_research = build_scope_graph()
    return _scope_research


# Backwards-compatible alias: ``scope_research`` lazily resolves to the compiled
# graph (not the getter function) so callers can use it directly like any other
# compiled LangGraph (e.g. ``.get_graph`` / ``.astream_events``).
def __getattr__(name: str):
    if name == "scope_research":
        return get_scope_graph()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")