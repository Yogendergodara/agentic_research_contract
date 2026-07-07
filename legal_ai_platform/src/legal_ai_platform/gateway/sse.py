"""SSE helpers and query streaming for POST /query."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from collections.abc import AsyncGenerator

from fastapi import Request

from legal_ai_platform.container import PlatformContainer
from legal_ai_platform.models.agent import AgentRequest, AgentResponse
from legal_ai_platform.orchestration.orchestrator import AgentNotFoundError

logger = logging.getLogger(__name__)

_SSE_HEADERS = {
    "Cache-Control": "no-cache",
    "Connection": "keep-alive",
    "X-Accel-Buffering": "no",
}

# Deep-mode research can run for several minutes and stays completely silent
# during the report synthesis/verification phase (no events are yielded while
# the LLM writes the report). Without traffic, an intermediary's idle/read
# timeout (the Java proxy, nginx, the browser) drops the connection and the UI
# shows "Unable to connect…" even though the backend finished successfully. We
# emit an SSE comment line on a fixed cadence during silent periods to keep the
# connection warm. Comment lines (": ...") are ignored by the EventSource spec
# and by our client parser, so they are a safe no-op payload.
_HEARTBEAT_INTERVAL_S = 15.0


def wants_sse_stream(request: Request) -> bool:
    """Return True when the client requested an SSE response."""
    accept = (request.headers.get("accept") or "").lower()
    return "text/event-stream" in accept


def sse_line(payload: dict) -> str:
    """Format one SSE ``data:`` line."""
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


def sse_done() -> str:
    """Terminal SSE event."""
    return "data: [DONE]\n\n"


def sse_comment(text: str = "keepalive") -> str:
    """Format an SSE comment line.

    Comment lines keep the TCP connection alive without emitting a ``data:``
    event, so clients and proxies treat them as a no-op heartbeat.
    """
    return f": {text}\n\n"


async def _drain_with_heartbeat(
    agen: AsyncGenerator[dict, None],
    request: Request,
) -> AsyncGenerator[str, None]:
    """Yield SSE lines from ``agen``, injecting heartbeat comments while silent.

    The agent's ``__anext__`` runs as a single persistent task across heartbeat
    ticks; we never cancel it mid-flight (which would corrupt the generator),
    we only wait on it with a timeout and emit a comment when it has not yet
    produced the next event.
    """
    pending: asyncio.Future | None = None
    try:
        while True:
            if pending is None:
                pending = asyncio.ensure_future(agen.__anext__())
            done, _ = await asyncio.wait({pending}, timeout=_HEARTBEAT_INTERVAL_S)
            if not done:
                if await request.is_disconnected():
                    break
                yield sse_comment()
                continue
            try:
                event = pending.result()
            except StopAsyncIteration:
                pending = None
                break
            pending = None
            if await request.is_disconnected():
                break
            if not event:
                continue
            if "content" in event and not str(event.get("content") or ""):
                continue
            yield sse_line(event)
            await asyncio.sleep(0)
    finally:
        if pending is not None:
            pending.cancel()
            with contextlib.suppress(BaseException):
                await pending
        aclose = getattr(agen, "aclose", None)
        if aclose is not None:
            with contextlib.suppress(Exception):
                await aclose()


def agent_response_to_sse_events(response: AgentResponse) -> list[dict]:
    """Convert a synchronous AgentResponse to SSE payload dicts."""
    events: list[dict] = []
    if response.output:
        events.append({"content": response.output})
    if response.artifacts:
        events.append({"artifacts": response.artifacts})
    return events


async def stream_query(
    container: PlatformContainer,
    body: AgentRequest,
    request: Request,
) -> AsyncGenerator[str, None]:
    """Yield SSE lines for a /query request."""
    try:
        task_type, agent = container.orchestrator.resolve(body)
        logger.info("query stream task_type=%s agent=%s", task_type, agent.agent_type)

        execute_sse = getattr(agent, "execute_sse_stream", None)
        if execute_sse is not None:
            async for line in _drain_with_heartbeat(execute_sse(body), request):
                yield line
        else:
            yield sse_line({"status": "thinking", "label": "Analyzing your query…"})
            await asyncio.sleep(0)
            # agent.execute() can be slow and emits nothing until it returns;
            # heartbeat the connection while we wait for it.
            exec_task = asyncio.ensure_future(agent.execute(body))
            try:
                while True:
                    done, _ = await asyncio.wait(
                        {exec_task}, timeout=_HEARTBEAT_INTERVAL_S
                    )
                    if exec_task in done:
                        break
                    if await request.is_disconnected():
                        exec_task.cancel()
                        with contextlib.suppress(BaseException):
                            await exec_task
                        return
                    yield sse_comment()
            finally:
                if not exec_task.done():
                    exec_task.cancel()
                    with contextlib.suppress(BaseException):
                        await exec_task
            response = exec_task.result()
            response.task_type = task_type
            for event in agent_response_to_sse_events(response):
                yield sse_line(event)
                await asyncio.sleep(0)

        yield sse_done()
    except AgentNotFoundError as exc:
        yield sse_line({"content": str(exc)})
        yield sse_done()
    except Exception as exc:  # noqa: BLE001
        logger.exception("query stream failed")
        from deep_research_from_scratch.output_sanitizer import GRACEFUL_ERROR_MESSAGE

        yield sse_line({"content": GRACEFUL_ERROR_MESSAGE})
        yield sse_done()


def sse_response_headers() -> dict[str, str]:
    return dict(_SSE_HEADERS)
