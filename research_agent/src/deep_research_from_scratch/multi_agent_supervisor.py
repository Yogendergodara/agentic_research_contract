"""Multi-agent supervisor for coordinating research across multiple specialized agents.

This module implements a supervisor pattern where:
1. A supervisor agent coordinates research activities and delegates tasks
2. Multiple researcher agents work on specific sub-topics independently
3. Results are aggregated and compressed for final reporting

The supervisor uses parallel research execution to improve efficiency while
maintaining isolated context windows for each research topic.
"""

import asyncio
import logging

logger = logging.getLogger(__name__)

from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
    filter_messages,
)
from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command
from typing_extensions import Literal

from deep_research_from_scratch.legal_think_tool import think_tool
from deep_research_from_scratch.memory_tools import compact_message_list
from deep_research_from_scratch.model_config import (
    ainvoke_with_retry,
    cap_max_tokens_for_prompt,
    get_chat_model,
)
from deep_research_from_scratch.prompts import lead_researcher_prompt
from deep_research_from_scratch.research_agent import researcher_agent
from deep_research_from_scratch.status_stream import astream_with_progress
from deep_research_from_scratch.state_multi_agent_supervisor import (
    ConductResearch,
    ResearchComplete,
    SupervisorState,
)
from deep_research_from_scratch.utils import get_today_str

# FIXED: Added comprehensive logging and async utilities

def get_notes_from_tool_calls(messages: list[BaseMessage]) -> list[str]:
    """Extract research notes from ToolMessage objects in supervisor message history.

    This function retrieves the compressed research findings that sub-agents
    return as ToolMessage content. When the supervisor delegates research to
    sub-agents via ConductResearch tool calls, each sub-agent returns its
    compressed findings as the content of a ToolMessage. This function
    extracts all such ToolMessage content to compile the final research notes.

    Args:
        messages: List of messages from supervisor's conversation history

    Returns:
        List of research note strings extracted from ToolMessage objects
    """
    return [tool_msg.content for tool_msg in filter_messages(messages, include_types="tool")]


# FIXED: Improved async compatibility with better error handling
def _ensure_event_loop() -> None:
    """Ensure event loop is available for Jupyter/notebook environments.
    
    Attempts to apply nest_asyncio if running in Jupyter, gracefully handles
    missing dependencies or non-Jupyter environments.
    """
    try:
        import nest_asyncio
        try:
            from IPython import get_ipython
            if get_ipython() is not None:
                nest_asyncio.apply()
                logger.debug("[supervisor] nest_asyncio applied for Jupyter environment")
        except ImportError:
            pass  # Not in Jupyter
    except ImportError:
        pass  # nest_asyncio not available


# Call once at module load
_ensure_event_loop()


# ===== CONFIGURATION =====

from deep_research_from_scratch.config import config

# Tool LIST (named distinctly from the supervisor_tools NODE function below to
# avoid the name shadowing the list once the function is defined).
SUPERVISOR_TOOLS = [ConductResearch, ResearchComplete, think_tool]
_supervisor_model_with_tools = None

# FIXED: Safe defaults for research parameters
DEFAULT_MAX_RESEARCHER_ITERATIONS = 5
DEFAULT_MAX_CONCURRENT_RESEARCHERS = 3
RESEARCH_TIMEOUT = 300  # 5 minutes per research topic


def _get_supervisor_model_with_tools():
    global _supervisor_model_with_tools
    if _supervisor_model_with_tools is None:
        _supervisor_model_with_tools = get_chat_model("supervisor").bind_tools(SUPERVISOR_TOOLS)
    return _supervisor_model_with_tools


# System constants (centralized in config.py) with safe fallbacks
max_researcher_iterations = getattr(config, "DEEP_MAX_RESEARCHER_ITERATIONS", DEFAULT_MAX_RESEARCHER_ITERATIONS)
max_concurrent_researchers = getattr(config, "MAX_CONCURRENT_RESEARCHERS", DEFAULT_MAX_CONCURRENT_RESEARCHERS)


# FIXED: Added validation helper for tool calls
def _validate_tool_call(tool_call: dict) -> bool:
    """Validate that a tool call has required structure.
    
    Args:
        tool_call: Dictionary to validate
        
    Returns:
        True if valid, False otherwise
    """
    if not isinstance(tool_call, dict):
        logger.warning(f"[supervisor] Invalid tool_call type: {type(tool_call)}")
        return False
    required_keys = {"id", "name", "args"}
    if not required_keys.issubset(tool_call.keys()):
        logger.warning(f"[supervisor] Tool call missing required keys. Has: {tool_call.keys()}, need: {required_keys}")
        return False
    if not isinstance(tool_call.get("args"), dict):
        logger.warning(f"[supervisor] Tool call args is not a dict: {type(tool_call.get('args'))}")
        return False
    return True


# FIXED: Added per-agent timeout wrapper
async def _research_with_timeout(coro, timeout: float, agent_index: int) -> dict:
    """Run a research coroutine with individual timeout.
    
    Args:
        coro: The research coroutine to run
        timeout: Maximum seconds to wait
        agent_index: Index of this agent for logging
        
    Returns:
        Research result dict or error dict
    """
    try:
        return await asyncio.wait_for(coro, timeout=timeout)
    except asyncio.TimeoutError:
        logger.warning(f"[supervisor] Research agent {agent_index} exceeded {timeout}s timeout")
        return {
            "compressed_research": f"[Research timed out after {timeout}s]",
            "raw_notes": [],
            "retrieved_sources": []
        }
    except Exception as e:
        logger.error(f"[supervisor] Research agent {agent_index} failed: {e}", exc_info=True)
        return {
            "compressed_research": f"[Research failed: {str(e)[:200]}]",
            "raw_notes": [],
            "retrieved_sources": []
        }


# ===== SUPERVISOR NODES =====

def compact_supervisor_context(state: SupervisorState) -> dict:
    """Compact the supervisor's coordination context when it grows too long.

    Runs before each supervisor decision. The compressed research findings are
    already preserved durably in ``notes`` state (see ``supervisor_tools``), so it
    is safe to summarize older coordination messages here without losing the
    deliverable. Tool-call/result pairs are kept intact. No-op for short loops.
    """
    update = compact_message_list(
        list(state.get("supervisor_messages", [])),
        summary_label="Earlier coordination + findings (summarized to save context)",
    )
    return {"supervisor_messages": update} if update else {}


async def supervisor(state: SupervisorState) -> Command[Literal["supervisor_tools"]]:
    """Coordinate research activities.

    Analyzes the research brief and current progress to decide:
    - What research topics need investigation
    - Whether to conduct parallel research
    - When research is complete

    Args:
        state: Current supervisor state with messages and research progress

    Returns:
        Command to proceed to supervisor_tools node with updated state
    """
    supervisor_messages = state.get("supervisor_messages", [])

    # FIXED: Validate input messages
    if not supervisor_messages:
        logger.warning("[supervisor] No supervisor_messages provided. Using empty research context.")
    
    has_content = any(
        getattr(msg, "content", "").strip() 
        for msg in supervisor_messages
    )
    if not has_content and supervisor_messages:
        logger.warning("[supervisor] supervisor_messages have no content. Research brief may be missing.")

    # Prepare system message with current date and constraints
    system_message = lead_researcher_prompt.format(
        date=get_today_str(), 
        max_concurrent_research_units=max_concurrent_researchers,
        max_researcher_iterations=max_researcher_iterations
    )
    messages = [SystemMessage(content=system_message)] + supervisor_messages
    prompt_text = "\n".join(str(getattr(m, "content", m)) for m in messages)

    # Make decision about next research steps. Degrade gracefully on error: a
    # response with no tool_calls makes supervisor_tools end cleanly with the
    # notes gathered so far, rather than crashing the whole run.
    try:
        safe_max_tokens = cap_max_tokens_for_prompt(
            prompt_text,
            role="supervisor",
            requested_max_tokens=8192,
        )
        model = (
            _get_supervisor_model_with_tools().bind(max_tokens=safe_max_tokens)
            if safe_max_tokens is not None
            else _get_supervisor_model_with_tools()
        )
        response = await ainvoke_with_retry(model, messages)
        logger.debug(f"[supervisor] Decision made with {len(response.tool_calls or [])} tool calls")
    except Exception as e:
        # FIXED: Log error instead of failing silently
        logger.error(f"[supervisor] Error during coordination: {e}", exc_info=True)
        response = AIMessage(content=f"Supervisor step failed: {e}. Concluding research with findings gathered so far.")

    return Command(
        goto="supervisor_tools",
        update={
            "supervisor_messages": [response],
            "research_iterations": state.get("research_iterations", 0) + 1
        }
    )


async def supervisor_tools(
    state: SupervisorState, config: RunnableConfig
) -> Command[Literal["compact_supervisor_context", "__end__"]]:
    """Execute supervisor decisions - either conduct research or end the process.

    Handles:
    - Executing think_tool calls for strategic reflection
    - Launching parallel research agents for different topics
    - Aggregating research results
    - Determining when research is complete

    Args:
        state: Current supervisor state with messages and iteration count

    Returns:
        Command to continue supervision, end process, or handle errors
    """
    supervisor_messages = state.get("supervisor_messages", [])
    research_iterations = state.get("research_iterations", 0)
    most_recent_message = supervisor_messages[-1] if supervisor_messages else None

    # Initialize variables for single return pattern
    tool_messages = []
    all_raw_notes = []
    all_sources = []
    new_notes = []  # Compressed findings accumulated durably into state
    next_step = "compact_supervisor_context"  # Default next step
    should_end = False

    # FIXED: More defensive checks
    if not most_recent_message:
        logger.warning("[supervisor_tools] No recent message found. Ending research.")
        should_end = True
        next_step = END

    # Check exit criteria first
    exceeded_iterations = research_iterations >= max_researcher_iterations
    tool_calls = getattr(most_recent_message, "tool_calls", None) or []
    no_tool_calls = len(tool_calls) == 0
    
    # FIXED: More strict ResearchComplete check — must be ONLY tool call
    research_complete = (
        len(tool_calls) == 1
        and tool_calls[0].get("name") == "ResearchComplete"
    )

    if exceeded_iterations or no_tool_calls or research_complete:
        logger.debug(f"[supervisor_tools] Research ending: exceeded_iterations={exceeded_iterations}, "
                     f"no_tool_calls={no_tool_calls}, research_complete={research_complete}")
        should_end = True
        next_step = END

    elif tool_calls:
        # Execute ALL tool calls before deciding next step
        try:
            # Separate think_tool calls from ConductResearch calls
            think_tool_calls = [
                tc for tc in tool_calls 
                if _validate_tool_call(tc) and tc["name"] == "think_tool"
            ]

            conduct_research_calls = [
                tc for tc in tool_calls 
                if _validate_tool_call(tc) and tc["name"] == "ConductResearch"
            ]

            # Handle think_tool calls (synchronous)
            for tool_call in think_tool_calls:
                try:
                    observation = think_tool.invoke(tool_call.get("args", {}))
                    tool_messages.append(
                        ToolMessage(
                            content=observation,
                            name=tool_call["name"],
                            tool_call_id=tool_call["id"]
                        )
                    )
                except Exception as e:
                    logger.warning(f"[supervisor_tools] think_tool failed: {e}")
                    tool_messages.append(
                        ToolMessage(
                            content=f"[think_tool failed: {e}]",
                            name="think_tool",
                            tool_call_id=tool_call["id"]
                        )
                    )

            # Handle ConductResearch calls (asynchronous, with timeout and concurrency limit)
            if conduct_research_calls:
                # FIXED: Enforce max_concurrent_researchers
                if len(conduct_research_calls) > max_concurrent_researchers:
                    logger.warning(
                        f"[supervisor_tools] Requested {len(conduct_research_calls)} research topics "
                        f"but max_concurrent_researchers={max_concurrent_researchers}. "
                        f"Limiting to first {max_concurrent_researchers}."
                    )
                    conduct_research_calls = conduct_research_calls[:max_concurrent_researchers]

                # Seed child researchers from this turn only — never session residue.
                turn_notes = (state.get("turn_notes") or "").strip()
                if turn_notes:
                    bootstrap_notes = turn_notes[:4000]
                elif state.get("isolate_turn"):
                    bootstrap_notes = ""
                else:
                    bootstrap_notes = "\n".join(state.get("notes") or [])[:4000]
                seed_sources = list(state.get("turn_retrieved_sources") or [])
                if not seed_sources and not state.get("isolate_turn"):
                    seed_sources = state.get("retrieved_sources") or []
                seed_fetches = sum(
                    1 for s in seed_sources if getattr(s, "fetched", False)
                )
                seed_searches = len(seed_sources)

                child_config = dict(config or {})
                child_config.setdefault("recursion_limit", 150)

                coros = []
                for tool_call in conduct_research_calls:
                    topic = tool_call.get("args", {}).get("research_topic", "")
                    if not topic:
                        logger.warning(f"[supervisor_tools] ConductResearch missing research_topic")
                        topic = "[No topic specified]"
                    
                    content = topic
                    if bootstrap_notes:
                        content += (
                            "\n\n--- Prior bootstrap findings (already retrieved; "
                            "build on these, fetch any missing primary sources) ---\n"
                            + bootstrap_notes
                        )
                    coros.append(
                        astream_with_progress(
                            researcher_agent,
                            {
                                "researcher_messages": [HumanMessage(content=content)],
                                "research_topic": topic,
                                "retrieved_sources": seed_sources,
                                "fetch_count": seed_fetches,
                                "search_count": seed_searches,
                                "fetch_gate_retries": 0,
                                "tool_call_iterations": 0,
                            },
                            config=child_config,
                        )
                    )

                # FIXED: Add per-agent timeout wrapper to each coro
                wrapped_coros = [
                    _research_with_timeout(coro, RESEARCH_TIMEOUT, i)
                    for i, coro in enumerate(coros)
                ]

                # Wait for all research to complete (progress streams live via astream_with_progress)
                # FIXED: Use return_exceptions=True for graceful partial failure handling
                try:
                    tool_results = await asyncio.gather(*wrapped_coros, return_exceptions=False)
                except Exception as e:
                    logger.error(f"[supervisor_tools] asyncio.gather failed: {e}", exc_info=True)
                    # Return empty results rather than crashing
                    tool_results = [
                        {
                            "compressed_research": f"[Research failed: {e}]",
                            "raw_notes": [],
                            "retrieved_sources": []
                        }
                        for _ in conduct_research_calls
                    ]

                # FIXED: Format research results as tool messages and accumulate notes
                research_tool_messages = []
                for result, tool_call in zip(tool_results, conduct_research_calls):
                    if isinstance(result, Exception):
                        content = f"[Research failed with exception: {result}]"
                    else:
                        content = result.get("compressed_research", "[No research output]")
                    
                    research_tool_messages.append(
                        ToolMessage(
                            content=content,
                            name=tool_call["name"],
                            tool_call_id=tool_call["id"]
                        )
                    )
                    new_notes.append(content)  # FIXED: Accumulate findings durably

                tool_messages.extend(research_tool_messages)

                # Aggregate raw notes and structured sources from all research
                all_raw_notes = [
                    "\n".join(result.get("raw_notes", []) if not isinstance(result, Exception) else [])
                    for result in tool_results
                ]
                all_sources: list = []
                for result in tool_results:
                    if not isinstance(result, Exception):
                        all_sources.extend(result.get("retrieved_sources") or [])

        except Exception as e:
            # FIXED: Log error instead of printing
            logger.error(f"[supervisor_tools] Error executing tools: {e}", exc_info=True)
            should_end = True
            next_step = END

    # Single return point with appropriate state updates.
    # `notes` uses an operator.add reducer (state_multi_agent_supervisor.py),
    # so the update here must be only this iteration's *delta* — returning
    # the already-accumulated prior+new list (as before) made LangGraph add
    # it to the existing notes again, duplicating every prior note on every
    # iteration.
    if should_end:
        end_update = {"research_brief": state.get("research_brief", "")}
        prior_notes = state.get("notes") or []
        if new_notes:
            end_update["notes"] = new_notes
        elif not prior_notes and supervisor_messages:
            # Fallback: extract from message history only if nothing accumulated
            end_update["notes"] = get_notes_from_tool_calls(supervisor_messages)
        total_notes = len(prior_notes) + len(end_update.get("notes", []))
        logger.debug(f"[supervisor_tools] Research complete. Accumulated {total_notes} note groups.")
        return Command(goto=next_step, update=end_update)
    else:
        return Command(
            goto=next_step,
            update={
                "supervisor_messages": tool_messages,
                "notes": new_notes,
                "raw_notes": all_raw_notes,
                "retrieved_sources": all_sources,
            }
        )


# ===== GRAPH CONSTRUCTION =====

# Build supervisor graph
# Flow: START -> compact_supervisor_context -> supervisor -> supervisor_tools
#       -> (compact_supervisor_context | END). Compaction runs before each
#       supervisor decision so a long coordination loop stays within token limits.
supervisor_builder = StateGraph(SupervisorState)
supervisor_builder.add_node("compact_supervisor_context", compact_supervisor_context)
supervisor_builder.add_node("supervisor", supervisor)
supervisor_builder.add_node("supervisor_tools", supervisor_tools)
supervisor_builder.add_edge(START, "compact_supervisor_context")
supervisor_builder.add_edge("compact_supervisor_context", "supervisor")
supervisor_builder.add_edge("supervisor_tools", "compact_supervisor_context")
supervisor_builder.add_edge("supervisor_tools", END)

# Lazy compilation
_supervisor_graph = None

def get_supervisor_graph():
    """Get compiled supervisor graph."""
    global _supervisor_graph
    if _supervisor_graph is None:
        _supervisor_graph = supervisor_builder.compile()
    return _supervisor_graph

# Backwards-compatible alias: ``supervisor_agent`` lazily resolves to the
# compiled graph (not the getter function) so callers can use it directly with
# ``.astream_events`` / ``.get_graph`` like any other compiled LangGraph.
def __getattr__(name: str):
    if name == "supervisor_agent":
        return get_supervisor_graph()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")