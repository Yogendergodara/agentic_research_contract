"""V1 API routes — intent classification and routing."""

from __future__ import annotations

import logging
import uuid
from collections.abc import AsyncGenerator
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from legal_ai_platform.auth.dependencies import (
    enrich_agent_request,
    get_current_principal,
    get_db,
    get_optional_bearer_token,
)
from legal_ai_platform.auth.principal import Principal
from legal_ai_platform.container import PlatformContainer
from legal_ai_platform.gateway.sse import (
    sse_done,
    sse_line,
    sse_response_headers,
    wants_sse_stream,
)
from legal_ai_platform.models.agent import AgentRequest

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1")


class V1QueryRequest(BaseModel):
    """Request body for POST /api/v1/query."""

    query: str
    session_id: str | None = None
    files: list[Any] | None = None
    parties: list[str] | None = None
    research_type: str = "normal"
    ui_mode: str | None = None
    tenant_id: str | None = None
    user_id: str | None = None
    role: str | None = None
    conversation_history: list[dict[str, str]] | None = Field(
        default=None,
        description=(
            "Prior conversation turns as [{role, content}] dicts. "
            "Enables context-aware intent classification and adaptive responses."
        ),
    )


def build_tenant_context(body: V1QueryRequest, tenant_id: str | None) -> dict[str, Any]:
    """Prepare tenant context for intent classification and routing."""
    return {
        "tenant_id": tenant_id,
        "session_id": body.session_id,
        "uploaded_file": bool(body.files),
        "parties_mentioned": bool(body.parties),
        "research_type": body.research_type,
        "ui_mode": body.ui_mode,
    }


def _resolve_tenant_id(body: V1QueryRequest, principal: Principal) -> str | None:
    if body.tenant_id:
        return body.tenant_id
    return principal.tenant_id


async def _stream_v1_query(
    container: PlatformContainer,
    query: str,
    session_id: str,
    tenant_id: str | None,
    uploaded_files: list[Any] | None,
    research_type: str,
    tenant_context: dict[str, Any],
    conversation_history: list[dict[str, str]] | None = None,
) -> AsyncGenerator[str, None]:
    """Yield SSE lines from the intent-based orchestration flow."""
    try:
        async for event in container.intent_flow.process_query_stream(
            query=query,
            session_id=session_id,
            tenant_id=tenant_id,
            uploaded_files=uploaded_files,
            research_type=research_type,
            tenant_context=tenant_context,
            conversation_history=conversation_history,
        ):
            yield sse_line(event)
        yield sse_done()
    except Exception as exc:
        logger.exception("v1 stream error session_id=%s", session_id)
        yield sse_line({"content": f"Error: {exc}"})
        yield sse_done()


@router.post("/query")
async def handle_query_v1(
    body: V1QueryRequest,
    request: Request,
    principal: Annotated[Principal, Depends(get_current_principal)],
    db: Annotated[Session, Depends(get_db)],
    token: Annotated[str | None, Depends(get_optional_bearer_token)],
):
    """Intent extraction → routing → execution (v1 path).

    Returns a streaming SSE response when the client sends ``Accept: text/event-stream``,
    otherwise returns a plain JSON dict.
    """
    container: PlatformContainer = request.app.state.container

    session_id = body.session_id or str(uuid.uuid4())
    tenant_id = _resolve_tenant_id(body, principal)

    agent_request = enrich_agent_request(
        AgentRequest(
            query=body.query,
            session_id=session_id,
            tenant_id=tenant_id,
            user_id=body.user_id,
            role=body.role,
        ),
        principal,
        db,
        auth_token=token,
    )
    tenant_id = agent_request.tenant_id
    session_id = agent_request.session_id or session_id

    tenant_context = build_tenant_context(body, tenant_id)

    logger.info(
        "v1 query received session_id=%s tenant_id=%s query_len=%d stream=%s",
        session_id,
        tenant_id,
        len(body.query),
        wants_sse_stream(request),
    )

    if wants_sse_stream(request):
        return StreamingResponse(
            _stream_v1_query(
                container=container,
                query=body.query,
                session_id=session_id,
                tenant_id=tenant_id,
                uploaded_files=body.files,
                research_type=body.research_type,
                tenant_context=tenant_context,
                conversation_history=body.conversation_history,
            ),
            media_type="text/event-stream",
            headers=sse_response_headers(),
        )

    return await container.intent_flow.process_query(
        query=body.query,
        session_id=session_id,
        tenant_id=tenant_id,
        uploaded_files=body.files,
        research_type=body.research_type,
        tenant_context=tenant_context,
        conversation_history=body.conversation_history,
    )


@router.get("/health")
async def health_v1() -> dict[str, str]:
    """Health check for v1 API."""
    return {"status": "healthy", "version": "v1"}
