"""Research Agent — delegates to the appropriate strategy based on ResearchMode."""

from __future__ import annotations

import asyncio
import logging
import os
import re
import time
import uuid
from collections.abc import AsyncGenerator
from typing import Any

from langchain_core.messages import HumanMessage

from deep_research_from_scratch.platform_session_bridge import (
    activate_platform_session,
    clear_platform_session,
)

from legal_ai_platform.agents.base.base_agent import BaseAgent
from legal_ai_platform.agents.research.strategies import (
    DeepResearchStrategy,
    NormalResearchStrategy,
)
from legal_ai_platform.mcp.retrieval_client import RetrievalMCPClient
from legal_ai_platform.models.agent import AgentRequest, AgentResponse
from legal_ai_platform.models.research import ResearchMode, ResearchRequest, ResearchResponse
from legal_ai_platform.models.retrieval import RetrievalResult
from legal_ai_platform.observability.events import (
    Failure,
    Latency,
    ResearchCompleted,
    ResearchModeSelected,
)
from legal_ai_platform.observability.hooks import HookRegistry

logger = logging.getLogger(__name__)

# Hard wall-clock ceilings for SSE streaming per mode.
# Deep research can legitimately take several minutes; normal research is capped lower.
# Override via env vars if needed.
_SSE_TIMEOUT_NORMAL: float = float(
    os.environ.get("NORMAL_SSE_TIMEOUT_SECONDS")
    or os.environ.get("AGENT_TIMEOUT_SECONDS")
    or "300"
)
_SSE_TIMEOUT_DEEP: float = float(os.environ.get("DEEP_SSE_TIMEOUT_SECONDS") or "660")

# Sentinel used to signal that the producer task has finished
_STREAM_DONE = object()


# LangGraph nodes that produce LLM tokens we want to forward to the client in real-time.
# Progress events emitted by the research graph (see status_stream.py).
_PROGRESS_EVENTS: frozenset[str] = frozenset(
    {"group_start", "sub_step", "group_end", "done"}
)


def _extract_content_chunk(event: dict[str, Any]) -> str | None:
    """Pull a live answer token from a LangGraph custom-stream payload."""
    evt = event.get("event", "")

    if evt == "on_custom_event":
        data = event.get("data") or {}
        if isinstance(data, dict) and data.get("content"):
            return str(data["content"])
        return None

    if evt != "on_chain_stream":
        return None

    chunk = (event.get("data") or {}).get("chunk")
    if chunk is None:
        return None

    payload: Any = chunk
    if isinstance(chunk, tuple) and len(chunk) == 2 and chunk[0] == "custom":
        payload = chunk[1]

    if isinstance(payload, dict) and payload.get("content"):
        return str(payload["content"])
    return None


def _extract_progress_payload(event: dict[str, Any]) -> dict[str, Any] | None:
    """Pull a progress dict from LangGraph v2 stream events.

    ``get_stream_writer()`` payloads only surface when ``astream_events`` is
    called with ``stream_mode`` that includes ``"custom"``. They arrive as
    ``on_chain_stream`` chunks shaped like ``("custom", {...})`` or, on older
    paths, as ``on_custom_event``.
    """
    evt = event.get("event", "")

    if evt == "on_custom_event":
        data = event.get("data") or {}
        if isinstance(data, dict) and data.get("event") in _PROGRESS_EVENTS:
            return data
        return None

    if evt != "on_chain_stream":
        return None

    chunk = (event.get("data") or {}).get("chunk")
    if chunk is None:
        return None

    payload: Any = chunk
    if isinstance(chunk, tuple) and len(chunk) == 2 and chunk[0] == "custom":
        payload = chunk[1]

    if isinstance(payload, dict) and payload.get("event") in _PROGRESS_EVENTS:
        return payload
    return None


def _extract_confidence(report: str) -> str:
    """Parse the confidence level stated in the 'Brief Direct Answer' section."""
    m = re.search(
        r"Confidence:\s*\*\*\[?\s*(ESTABLISHED|LIKELY|UNCERTAIN|NOT[_ ]FOUND)\s*\]?\*\*",
        report or "",
        re.IGNORECASE,
    )
    if m:
        return m.group(1).upper().replace(" ", "_")
    if re.search(
        r"\b(unsettled|unclear|ambiguous|no binding precedent|conflicting views)\b",
        report or "",
        re.IGNORECASE,
    ):
        return "UNCERTAIN"
    return "ESTABLISHED"


def _effective_session_id(session_id: str | None) -> str:
    return session_id or f"guest-{uuid.uuid4()}"


def _build_run_config(request: AgentRequest, session_id: str) -> dict[str, Any]:
    configurable: dict[str, Any] = {
        "thread_id": session_id,
        "tenant_id": request.tenant_id,
        "research_mode": request.mode.value,
    }
    if request.user_id:
        configurable["user_id"] = request.user_id
    if request.role:
        configurable["role"] = request.role
    auth_token = request.context.get("auth_token")
    if auth_token:
        configurable["auth_token"] = auth_token
    # Pass context-awareness fields so the research graph can adapt response format
    if request.response_strategy:
        configurable["response_strategy"] = request.response_strategy
    if request.response_max_length:
        configurable["response_max_length"] = request.response_max_length
    if request.response_required_sections:
        configurable["required_sections"] = request.response_required_sections
    if request.conversation_history:
        configurable["conversation_history"] = request.conversation_history
    if request.project_id:
        configurable["project_id"] = request.project_id
    session_block = request.context.get("session") or {}
    matter_id = request.matter_id or session_block.get("matter_id")
    if not matter_id:
        matter_id = (session_block.get("matter") or {}).get("matter_id")
    if matter_id:
        configurable["matter_id"] = matter_id
    original_query = request.context.get("original_query")
    if original_query:
        configurable["original_query"] = original_query
    resolved_entity = request.context.get("resolved_entity")
    if resolved_entity:
        configurable["resolved_entity"] = resolved_entity
    # LangGraph default recursion_limit is 25, which is too low for the deep
    # research supervisor loop (up to 15 iterations × 3 nodes = 45+ steps).
    return {"configurable": configurable, "recursion_limit": 150}


def _seed_retrieval_context(run_config: dict[str, Any]) -> None:
    """Set the retrieval bridge's contextvars from run_config in the CURRENT task.

    Must run before the graph starts (and before the producer task is created).
    The research graph's sync nodes execute in LangGraph's threadpool with a
    copy of this task's context; setting tenant/user/role/auth_token here makes
    them — and the retrieval-mcp calls the nodes fan out — carry the bearer token.
    Without it, only load_memory (which sets the same vars) had the token, in its
    own node-thread copy, so the searcher node's retrieval calls 401'd.
    """
    configurable = run_config.get("configurable") or {}
    try:
        from deep_research_from_scratch.retrieval_bridge import set_request_context

        set_request_context(
            tenant_id=configurable.get("tenant_id"),
            user_id=configurable.get("user_id"),
            role=configurable.get("role"),
            auth_token=configurable.get("auth_token"),
        )
    except Exception:  # noqa: BLE001 - never block research on context seeding
        logger.warning("failed to seed retrieval bridge context", exc_info=True)


from deep_research_from_scratch.output_sanitizer import GRACEFUL_ERROR_MESSAGE
from deep_research_from_scratch.report_sources import strip_status_tags


def _strip_confidence_markers(text: str) -> str:
    """Remove inline status/confidence tags from user-facing report text."""
    return strip_status_tags(text)


class _ConfidenceMarkerStreamFilter:
    """Strip status/confidence markers from streamed tokens across chunk boundaries.

    Markers may be split across LLM tokens (e.g. ``[VER`` + ``IFIED]``), so a
    naive per-chunk regex misses them. This buffers any tail that could still be
    the start of a marker (an unclosed ``[`` or trailing ``*`` that may precede
    ``**[``) and only flushes text that is safe to emit.
    """

    def __init__(self) -> None:
        self._pending = ""

    def push(self, chunk: str) -> str:
        if not chunk:
            return ""
        self._pending = _strip_confidence_markers(self._pending + chunk)
        return self._flush_safe()

    def flush(self) -> str:
        remaining = _strip_confidence_markers(self._pending)
        self._pending = ""
        return remaining

    def _flush_safe(self) -> str:
        pending = self._pending
        hold_start = len(pending)

        # Hold back from an unclosed '[' — it may complete into a marker. Also
        # back up over up to two '*' wrapping the bracket (e.g. '**[').
        idx = pending.rfind("[")
        if idx != -1 and "]" not in pending[idx:]:
            k = idx
            while k > 0 and pending[k - 1] == "*" and idx - k < 2:
                k -= 1
            hold_start = min(hold_start, k)

        # Hold back up to two trailing '*' that could begin a '**[' wrapper.
        j = len(pending)
        while j > 0 and pending[j - 1] == "*":
            j -= 1
        if 0 < len(pending) - j <= 2:
            hold_start = min(hold_start, j)

        flush, self._pending = pending[:hold_start], pending[hold_start:]
        return flush


class ResearchAgent(BaseAgent):
    """Legal research agent backed by two LangGraph pipelines.

    Mode selection:
      ResearchMode.NORMAL (default) → NormalResearchStrategy  — fast, concise
      ResearchMode.DEEP             → DeepResearchStrategy    — exhaustive memo

    Both strategies share the same retrieval infrastructure and memory backend.
    The compiled graphs are created once at startup and reused across requests.
    """

    agent_type = "research"

    def __init__(
        self,
        retrieval_client: RetrievalMCPClient,
        hooks: HookRegistry | None = None,
        *,
        timeout_seconds: float | None = None,
    ) -> None:
        super().__init__(hooks=hooks)
        self._retrieval_client = retrieval_client
        self._timeout_seconds = timeout_seconds if timeout_seconds and timeout_seconds > 0 else None
        # Compile both strategies once at agent startup.
        self._strategies = {
            ResearchMode.NORMAL: NormalResearchStrategy(),
            ResearchMode.DEEP: DeepResearchStrategy(),
        }

    async def execute(self, request: AgentRequest) -> AgentResponse:
        """Run the research pipeline for the given query and mode."""
        session_id = _effective_session_id(request.session_id)
        mode = request.mode  # already has a default of NORMAL from AgentRequest

        self.hooks.emit(
            ResearchModeSelected(
                mode=mode.value,
                query_length=len(request.query),
            )
        )

        research_request = ResearchRequest(
            query=request.query,
            mode=mode,
            context=request.context,
            tenant_id=request.tenant_id,
            max_results=request.max_results,
            session_id=session_id,
            user_id=request.user_id,
            role=request.role,
        )
        run_config = _build_run_config(request, session_id)
        # See execute_sse_stream: seed the retrieval bridge context in this task so
        # the graph's threadpool nodes (and their retrieval-mcp calls) carry the
        # bearer token instead of 401'ing.
        _seed_retrieval_context(run_config)

        strategy = self._strategies[mode]
        graph = strategy.graph

        logger.info(
            "research execute start mode=%s session_id=%s query_len=%d tenant_id=%s",
            mode.value,
            session_id,
            len(request.query),
            request.tenant_id,
        )
        session_block = request.context.get("session") or {}
        platform_active = bool(session_block.get("platform_owns_session"))

        started = time.perf_counter()
        try:
            if platform_active:
                activate_platform_session(session_block)
            coro = graph.ainvoke(
                {"messages": [HumanMessage(content=research_request.query)]},
                config=run_config,
            )
            if self._timeout_seconds is not None:
                result = await asyncio.wait_for(coro, timeout=self._timeout_seconds)
            else:
                result = await coro

            research_response = self._build_research_response(result)
            research_directions = result.get("research_directions") or []
            latency_ms = (time.perf_counter() - started) * 1000
            metric_fields = self._metrics_from_response(research_response)
            retrieval_rounds = int(result.get("retrieval_round_count") or 0)

            self.hooks.emit(
                Latency(operation="research_agent.execute", latency_ms=latency_ms)
            )
            self.hooks.emit(
                ResearchCompleted(
                    mode=mode.value,
                    retrieval_rounds=retrieval_rounds,
                    citations_found=len(research_response.sources),
                    output_length=len(research_response.report),
                    latency_ms=latency_ms,
                    **metric_fields,
                )
            )
            logger.info(
                "research execute complete mode=%s session_id=%s sources=%d output_len=%d latency_ms=%.0f awaiting_input=%s",
                mode.value,
                session_id,
                len(research_response.sources),
                len(research_response.report),
                latency_ms,
                research_response.awaiting_input,
            )

            return AgentResponse(
                agent=self.agent_type,
                task_type="research",
                output=research_response.report,
                artifacts={
                    "research": research_response.model_dump(),
                    "mode": mode.value,
                },
                success=True,
                session_id=session_id,
                awaiting_input=research_response.awaiting_input,
                research_directions=research_directions,
            )
        except asyncio.TimeoutError:
            latency_ms = (time.perf_counter() - started) * 1000
            logger.warning(
                "research execute timeout mode=%s session_id=%s timeout_s=%s latency_ms=%.0f",
                mode.value,
                session_id,
                self._timeout_seconds,
                latency_ms,
            )
            self.hooks.emit(
                Failure(
                    operation="research_agent.execute",
                    error=f"timed out after {self._timeout_seconds}s",
                    recoverable=False,
                )
            )
            return AgentResponse(
                agent=self.agent_type,
                task_type="research",
                output="",
                error=f"Research timed out after {self._timeout_seconds}s",
                success=False,
                session_id=session_id,
            )
        except Exception as exc:  # noqa: BLE001
            latency_ms = (time.perf_counter() - started) * 1000
            logger.exception(
                "research execute failed mode=%s session_id=%s latency_ms=%.0f",
                mode.value,
                session_id,
                latency_ms,
            )
            self.hooks.emit(
                Latency(operation="research_agent.execute", latency_ms=latency_ms)
            )
            return AgentResponse(
                agent=self.agent_type,
                task_type="research",
                output="",
                error=str(exc),
                success=False,
                session_id=session_id,
            )
        finally:
            if platform_active:
                clear_platform_session()

    async def execute_sse_stream(
        self, request: AgentRequest
    ) -> AsyncGenerator[dict[str, Any], None]:
        """Stream research for POST /query SSE contract.

        Yields Claude-style step progress events:
          ``group_start`` / ``sub_step`` / ``group_end`` / ``done``
        plus ``content`` answer chunks and final ``artifacts``.
        """
        session_id = _effective_session_id(request.session_id)
        mode = request.mode
        run_config = _build_run_config(request, session_id)
        # Seed the retrieval bridge's request context (tenant/user/role/auth_token)
        # in THIS task before the graph starts. The research graph's sync nodes run
        # in LangGraph's threadpool, each with a copy of the context taken at
        # dispatch. load_memory calls set_request_context too, but that mutates only
        # its own node-thread copy — the sibling researcher node (which does the
        # retrieval-mcp search) never sees it, so its calls went out with no bearer
        # token and retrieval-mcp (AUTH_REQUIRED=true) returned 401 -> zero sources.
        # Setting it here (and before asyncio.create_task(_producer), which snapshots
        # the context) makes the token visible to every node + the retrieval bridge.
        _seed_retrieval_context(run_config)
        strategy = self._strategies[mode]
        graph = strategy.graph
        started = time.perf_counter()
        streaming_started = False
        progress_done_emitted = False
        marker_filter = _ConfidenceMarkerStreamFilter()

        logger.info(
            "research sse stream start mode=%s session_id=%s query_len=%d",
            mode.value,
            session_id,
            len(request.query),
        )

        stream_timeout = (
            _SSE_TIMEOUT_DEEP if mode == ResearchMode.DEEP else _SSE_TIMEOUT_NORMAL
        )

        # Feed graph events into a queue via a background task so we can apply a
        # total wall-clock deadline without corrupting the async generator state.
        event_queue: asyncio.Queue[Any] = asyncio.Queue()

        async def _producer() -> None:
            try:
                async for ev in graph.astream_events(
                    {"messages": [HumanMessage(content=request.query)]},
                    config=run_config,
                    version="v2",
                    stream_mode=["updates", "custom"],
                ):
                    await event_queue.put(ev)
            except Exception as exc:  # noqa: BLE001
                await event_queue.put(exc)
            finally:
                await event_queue.put(_STREAM_DONE)

        producer_task = asyncio.create_task(_producer())
        deadline = asyncio.get_event_loop().time() + stream_timeout

        # Batch content chunks: yield only when buffer reaches 150 chars
        # or 80 ms have elapsed. Prevents flooding the browser with one
        # React re-render per LLM token (can be 6 000+ events per response).
        _BATCH_CHARS = 150
        _BATCH_SECS = 0.08
        content_buffer: list[str] = []
        last_content_yield: float = time.perf_counter()

        # Keepalive idle threshold: 15 s for normal mode, 60 s for deep mode
        # (deep mode post-write validation can block for several seconds).
        _keepalive_idle = 60.0 if mode == ResearchMode.DEEP else 15.0

        try:
            while True:
                remaining = deadline - asyncio.get_event_loop().time()
                if remaining <= 0:
                    producer_task.cancel()
                    raise asyncio.TimeoutError()
                try:
                    item = await asyncio.wait_for(
                        event_queue.get(),
                        timeout=min(remaining, _keepalive_idle),
                    )
                except asyncio.TimeoutError:
                    # Deep-mode writer/verifier can run several minutes without
                    # LangGraph stream events. Do not cancel the producer on idle;
                    # emit a keepalive so the UI and proxies stay connected.
                    if remaining <= 0:
                        producer_task.cancel()
                        raise
                    # Flush any buffered content before the keepalive event so
                    # partial answer text reaches the browser.
                    if content_buffer:
                        yield {"content": "".join(content_buffer)}
                        content_buffer.clear()
                        last_content_yield = time.perf_counter()
                    yield {
                        "event": "sub_step",
                        "group_id": "write",
                        "sub_icon": "think",
                        "sub_text": "Still writing memorandum…",
                        "timestamp_ms": int(time.time() * 1000),
                    }
                    continue

                if item is _STREAM_DONE:
                    break
                if isinstance(item, BaseException):
                    raise item

                event = item
                progress = _extract_progress_payload(event)
                if progress is not None:
                    # Flush content buffer before a progress event so the browser
                    # receives answer text in the right order.
                    if content_buffer:
                        yield {"content": "".join(content_buffer)}
                        content_buffer.clear()
                        last_content_yield = time.perf_counter()
                    if progress.get("event") == "done":
                        progress_done_emitted = True
                    yield progress
                    continue

                content_chunk = _extract_content_chunk(event)
                if content_chunk:
                    streaming_started = True
                    cleaned = marker_filter.push(content_chunk)
                    if cleaned:
                        content_buffer.append(cleaned)
                        now = time.perf_counter()
                        if (
                            len("".join(content_buffer)) >= _BATCH_CHARS
                            or now - last_content_yield >= _BATCH_SECS
                        ):
                            yield {"content": "".join(content_buffer)}
                            content_buffer.clear()
                            last_content_yield = now

            # Flush any remaining buffered content before the tail flush.
            if content_buffer:
                yield {"content": "".join(content_buffer)}
                content_buffer.clear()

            tail = marker_filter.flush()
            if tail:
                yield {"content": tail}

            snapshot = await graph.aget_state(run_config)
            final_state: dict[str, Any] = (
                dict(snapshot.values) if snapshot and snapshot.values else {}
            )
            research_response = self._build_research_response(final_state)
            final_report = research_response.report

            if final_report and not streaming_started:
                chunk_size = 120
                for i in range(0, len(final_report), chunk_size):
                    chunk = final_report[i : i + chunk_size]
                    if chunk:
                        yield {"content": chunk}

            latency_ms = (time.perf_counter() - started) * 1000
            metric_fields = self._metrics_from_response(research_response)
            retrieval_rounds = int(final_state.get("retrieval_round_count") or 0)
            self.hooks.emit(
                Latency(operation="research_agent.execute_sse_stream", latency_ms=latency_ms)
            )
            self.hooks.emit(
                ResearchCompleted(
                    mode=mode.value,
                    retrieval_rounds=retrieval_rounds,
                    citations_found=len(research_response.sources),
                    output_length=len(final_report or ""),
                    latency_ms=latency_ms,
                    **metric_fields,
                )
            )

            if not progress_done_emitted:
                yield {"event": "done", "timestamp_ms": int(time.time() * 1000)}

            yield {
                "artifacts": {
                    "research": research_response.model_dump(),
                    "mode": mode.value,
                }
            }

        except asyncio.TimeoutError:
            latency_ms = (time.perf_counter() - started) * 1000
            logger.warning(
                "research sse stream timed out mode=%s session_id=%s timeout_s=%.0f latency_ms=%.0f",
                mode.value,
                session_id,
                stream_timeout,
                latency_ms,
            )
            self.hooks.emit(
                Failure(
                    operation="research_agent.execute_sse_stream",
                    error=f"stream timed out after {stream_timeout:.0f}s",
                    recoverable=False,
                )
            )
            yield {"event": "timeout", "timeout_seconds": stream_timeout}
            if streaming_started:
                yield {
                    "content": (
                        f"\n\n---\n*Research timed out after {stream_timeout:.0f} s — "
                        "the response above may be incomplete.*"
                    )
                }
            else:
                yield {
                    "content": (
                        f"Research exceeded the {stream_timeout:.0f} s time limit before "
                        "generating an answer. Please retry"
                        + (
                            ", or switch to Normal mode for faster results."
                            if mode == ResearchMode.DEEP
                            else " — retrieval or the LLM may be slow; try a shorter query."
                        )
                    )
                }
            yield {"event": "done", "timestamp_ms": int(time.time() * 1000)}
        except Exception as exc:  # noqa: BLE001
            logger.exception(
                "research sse stream failed mode=%s session_id=%s",
                mode.value,
                session_id,
            )
            self.hooks.emit(
                Failure(
                    operation="research_agent.execute_sse_stream",
                    error=str(exc),
                    recoverable=False,
                )
            )
            yield {"content": GRACEFUL_ERROR_MESSAGE}
        finally:
            if not producer_task.done():
                producer_task.cancel()
                try:
                    await producer_task
                except (asyncio.CancelledError, Exception):
                    pass

    def _build_research_response(self, state: dict[str, Any]) -> ResearchResponse:
        """Map LangGraph final state to ResearchResponse."""
        verification = state.get("verification")
        verification_dict = None
        if verification is not None:
            verification_dict = (
                verification.model_dump()
                if hasattr(verification, "model_dump")
                else dict(verification)
            )

        metrics_obj = state.get("research_metrics")
        metrics_dict = None
        if metrics_obj is not None:
            metrics_dict = (
                metrics_obj.model_dump()
                if hasattr(metrics_obj, "model_dump")
                else dict(metrics_obj)
            )
        elif verification_dict and verification_dict.get("metrics"):
            metrics_dict = verification_dict["metrics"]

        claims_raw = state.get("validated_claims") or []
        claims = [
            c.model_dump() if hasattr(c, "model_dump") else dict(c)
            for c in claims_raw
        ]

        final_report = state.get("final_report")
        awaiting_input = not bool(final_report)
        report = _strip_confidence_markers(final_report or self._last_ai_text(state))

        sources = self._map_retrieved_sources(state.get("turn_retrieved_sources") or [])

        return ResearchResponse(
            report=report,
            research_brief=state.get("research_brief"),
            sources=sources,
            raw_notes=state.get("raw_notes", []),
            verification=verification_dict,
            metrics=metrics_dict,
            claims=claims,
            awaiting_input=awaiting_input,
        )

    @staticmethod
    def _metrics_from_response(response: ResearchResponse) -> dict[str, object]:
        """Extract observability metric fields from a research response."""
        metrics = response.metrics or {}
        if not metrics and response.verification:
            metrics = response.verification.get("metrics") or {}
        return {
            "research_type": str(metrics.get("research_type", "") or ""),
            "research_type_confidence": float(
                metrics.get("research_type_confidence", 0.0) or 0.0
            ),
            "citation_coverage_pct": float(metrics.get("citation_coverage_pct", 0.0)),
            "unsupported_claim_pct": float(metrics.get("unsupported_claim_pct", 0.0)),
            "hallucination_rate_pct": float(metrics.get("hallucination_rate_pct", 0.0)),
            "source_quality_score": float(metrics.get("source_quality_score", 0.0)),
            "relevance_score": float(metrics.get("relevance_score", 0.0)),
            "coverage_completeness_pct": float(
                metrics.get("coverage_completeness_pct", 0.0)
            ),
            "consensus_score": float(metrics.get("consensus_score", 0.0)),
            "overall_confidence_pct": float(metrics.get("overall_confidence_pct", 0.0)),
        }

    @staticmethod
    def _map_retrieved_sources(raw_sources: list[Any]) -> list[RetrievalResult]:
        """Convert graph-state RetrievedSource objects to API RetrievalResult."""
        mapped: list[RetrievalResult] = []
        for item in raw_sources:
            if hasattr(item, "model_dump"):
                data = item.model_dump()
            elif isinstance(item, dict):
                data = item
            else:
                continue
            url = str(data.get("url") or "")
            source_type = str(data.get("source_type") or "web")
            mapped.append(
                RetrievalResult(
                    source=source_type,
                    title=str(data.get("title") or ""),
                    url=url,
                    content=str(data.get("excerpt") or ""),
                    citation=str(data.get("citation") or ""),
                    score=1.0 if data.get("fetched") else 0.5,
                    metadata={
                        "authority_tier": data.get("authority_tier"),
                        "fetched": data.get("fetched"),
                        "source_type": source_type,
                    },
                )
            )
        return mapped

    @staticmethod
    def _last_ai_text(state: dict[str, Any]) -> str:
        """Return the content of the last assistant message, if any."""
        for message in reversed(state.get("messages", []) or []):
            content = getattr(message, "content", None)
            msg_type = getattr(message, "type", None)
            if msg_type == "ai" and isinstance(content, str) and content.strip():
                return content
        return ""

    async def check_retrieval_health(self) -> dict[str, Any]:
        """Check that the infra retrieval MCP server is reachable."""
        return await self._retrieval_client.health()
