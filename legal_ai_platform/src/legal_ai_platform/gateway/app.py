"""API Gateway — single entry point for all agent requests.

Architecture:
    Client → POST /query → QueryOrchestrator → AgentRegistry → Agent → MCP servers

Research and contract review both use this gateway only (no separate public review API).
"""

from __future__ import annotations

import asyncio
import logging
import time
from contextlib import asynccontextmanager
from typing import Annotated, Any

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

from legal_ai_platform.auth.dependencies import (
    enrich_agent_request,
    get_current_principal,
    get_db,
    get_optional_bearer_token,
)
from legal_ai_platform.auth.principal import Principal
from legal_ai_platform.container import PlatformContainer, get_container
from legal_ai_platform.mcp.auth_context import set_outbound_auth_token
from legal_ai_platform.db.session import init_db
from legal_ai_platform.gateway.auth_routes import router as auth_router
from legal_ai_platform.gateway.v1_routes import router as v1_router
from legal_ai_platform.gateway.sse import (
    sse_response_headers,
    stream_query,
    wants_sse_stream,
)
from legal_ai_platform.models.agent import AgentRequest, AgentResponse
from legal_ai_platform.observability.logging_setup import sanitize_for_log
from legal_ai_platform.orchestration.orchestrator import AgentNotFoundError, ReviewPayloadError


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Manage platform container lifecycle."""
    from legal_ai_platform.config import get_settings
    from legal_ai_platform.observability.logging_setup import configure_logging

    settings = get_settings()
    configure_logging(settings.platform_log_level)

    container = get_container()
    init_db(container.settings.database_url)
    app.state.container = container
    logger.info(
        "platform started auth_required=%s retrieval_url=%s",
        settings.auth_required,
        settings.retrieval_server_url,
    )
    yield
    await container.shutdown()
    logger.info("platform shutdown complete")


app = FastAPI(
    title="Legal AI Platform",
    description="Unified API gateway for research, contract review, and future legal agents",
    version="0.2.0",
    lifespan=lifespan,
)

app.include_router(auth_router)
app.include_router(v1_router)


@app.get("/health")
async def health() -> dict[str, Any]:
    """Health check including downstream MCP servers."""
    container: PlatformContainer = app.state.container
    checks: dict[str, Any] = {"status": "ok", "service": "legal-ai-platform", "version": "0.2.0"}

    try:
        retrieval = await container.retrieval_client.health()
        checks["retrieval_mcp"] = retrieval.get("status", "unknown")
    except Exception as exc:  # noqa: BLE001
        checks["retrieval_mcp"] = f"error: {exc}"
        checks["status"] = "degraded"

    try:
        document = await container.document_client.health()
        checks["document_mcp"] = document.get("status", "unknown")
    except Exception as exc:  # noqa: BLE001
        checks["document_mcp"] = f"error: {exc}"
        checks["status"] = "degraded"

    try:
        reasoning = await container.reasoning_client.health()
        checks["reasoning_mcp"] = reasoning.get("status", "unknown")
        checks["reasoning_provider"] = reasoning.get("provider")
        if reasoning.get("status") not in (None, "ok"):
            checks["status"] = "degraded"
    except Exception as exc:  # noqa: BLE001
        checks["reasoning_mcp"] = f"error: {exc}"
        checks["status"] = "degraded"

    return checks


@app.get("/agents")
async def list_agents() -> dict[str, Any]:
    """List agents registered with the orchestrator."""
    container: PlatformContainer = app.state.container
    return {
        "agents": container.registry.discover(),
        "entrypoint": "POST /query",
    }


@app.get("/metrics")
async def metrics() -> dict[str, Any]:
    """In-memory counters aggregated from observability events (reset on restart)."""
    container: PlatformContainer = app.state.container
    return container.metrics.snapshot()


@app.get("/sessions/{thread_id}")
async def get_session(thread_id: str, tenant_id: str = "default") -> dict[str, Any]:
    """Read unified session state (transcript, matter, summary)."""
    container: PlatformContainer = app.state.container
    # Blocking DB/file I/O — offload so it doesn't stall the event loop.
    state = await asyncio.to_thread(container.session_service.get_session, tenant_id, thread_id)
    if state is None:
        raise HTTPException(status_code=404, detail=f"Session not found: {thread_id}")
    return state.model_dump(mode="json")


@app.delete("/sessions/{thread_id}")
async def delete_session(
    thread_id: str,
    tenant_id: str = "default",
    cleanup_legacy_research: bool = True,
) -> dict[str, Any]:
    """Delete unified session state for a thread."""
    container: PlatformContainer = app.state.container
    # Blocking DB/file I/O — offload so it doesn't stall the event loop.
    result = await asyncio.to_thread(
        container.session_service.delete_session,
        tenant_id,
        thread_id,
        cleanup_legacy_research=cleanup_legacy_research,
    )
    if not result["deleted"] and not result["legacy_research_files_removed"]:
        raise HTTPException(status_code=404, detail=f"Session not found: {thread_id}")
    return result


@app.post("/query", response_model=AgentResponse)
async def query(
    body: AgentRequest,
    request: Request,
    principal: Annotated[Principal, Depends(get_current_principal)],
    db: Annotated[Session, Depends(get_db)],
    token: Annotated[str | None, Depends(get_optional_bearer_token)],
) -> AgentResponse:
    """Submit a legal query to the orchestrator (research, review, or future agents).

    Returns SSE (``text/event-stream``) when the client sends
    ``Accept: text/event-stream``; otherwise returns plain JSON (Format A).
    """
    # Downstream retrieval-mcp/document-mcp/reasoning-mcp calls made while
    # handling this request reuse this same already-validated token (see
    # mcp/auth_context.py) — those services also require AUTH_REQUIRED=true now.
    set_outbound_auth_token(token)
    # enrich_agent_request does a sync DB call (SessionRegistry.authorize) —
    # offload so it doesn't stall the event loop for other in-flight requests.
    body = await asyncio.to_thread(enrich_agent_request, body, principal, db, auth_token=token)
    container: PlatformContainer = app.state.container
    started = time.perf_counter()
    logger.info(
        "query received body=%s sse=%s",
        sanitize_for_log(body.model_dump()),
        wants_sse_stream(request),
    )

    if wants_sse_stream(request):
        return StreamingResponse(
            stream_query(container, body, request),
            media_type="text/event-stream",
            headers=sse_response_headers(),
        )

    try:
        response = await container.orchestrator.handle(body)
        logger.info(
            "query completed agent=%s task_type=%s success=%s elapsed_s=%.1f",
            response.agent,
            response.task_type,
            response.success,
            time.perf_counter() - started,
        )
        return response
    except ReviewPayloadError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except AgentNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


# ── Auto-title endpoint ───────────────────────────────────────────────────────

class _TitleRequest(BaseModel):
    query: str


class _TitleResponse(BaseModel):
    title: str


@app.post("/title", response_model=_TitleResponse)
async def generate_title(
    body: _TitleRequest,
    _: Annotated[Principal, Depends(get_current_principal)],
) -> _TitleResponse:
    """Generate a short (4-7 word) chat title from the first user query."""
    try:
        from research_agent.model_config import get_chat_model
        from langchain_core.messages import HumanMessage, SystemMessage

        model = get_chat_model("summarizer")
        resp = await model.ainvoke(
            [
                SystemMessage(
                    content=(
                        "Summarise the following legal query as a clear, specific title "
                        "of 4 to 7 words. Return ONLY the title text — no quotes, no "
                        "punctuation at the end, no explanation."
                    )
                ),
                HumanMessage(content=body.query[:500]),
            ]
        )
        raw = str(getattr(resp, "content", "")).strip().strip("\"'").strip()
        title = raw[:60] if raw else body.query[:56]
        return _TitleResponse(title=title)
    except Exception:  # noqa: BLE001
        logger.exception("title generation failed query_len=%d", len(body.query))
        return _TitleResponse(title=body.query[:56])
