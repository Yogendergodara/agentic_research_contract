"""V1 API routes — intent classification and routing."""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections import defaultdict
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
from legal_ai_platform.mcp.auth_context import set_outbound_auth_token
from legal_ai_platform.gateway.sse import (
    sse_done,
    sse_line,
    sse_response_headers,
    wants_sse_stream,
)
from legal_ai_platform.models.agent import AgentRequest

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1")

# Serializes read-modify-write edits to a given MEMORY.md index file so
# concurrent DELETE /memories requests can't race and drop each other's edits.
_memory_index_locks: defaultdict[str, asyncio.Lock] = defaultdict(asyncio.Lock)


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
    project_id: str | None = None
    matter_id: str | None = None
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
    auth_token: str | None = None,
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
            auth_token=auth_token,
        ):
            yield sse_line(event)
        yield sse_done()
    except Exception as exc:
        logger.exception("v1 stream error session_id=%s", session_id)
        from deep_research_from_scratch.output_sanitizer import GRACEFUL_ERROR_MESSAGE

        yield sse_line({"content": GRACEFUL_ERROR_MESSAGE})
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

    # Downstream retrieval-mcp/document-mcp/reasoning-mcp calls made while
    # handling this request reuse this same already-validated token (see
    # mcp/auth_context.py) — those services also require AUTH_REQUIRED=true now.
    set_outbound_auth_token(token)
    # enrich_agent_request does a sync DB call (SessionRegistry.authorize) —
    # offload so it doesn't stall the event loop for other in-flight requests.
    agent_request = await asyncio.to_thread(
        enrich_agent_request,
        AgentRequest(
            query=body.query,
            session_id=session_id,
            tenant_id=tenant_id,
            user_id=body.user_id,
            role=body.role,
            project_id=body.project_id,
            matter_id=body.matter_id,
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
                auth_token=token,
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
        auth_token=token,
    )


@router.get("/memories")
async def get_memories(
    principal: Annotated[Principal, Depends(get_current_principal)],
    project_id: str | None = None,
) -> list[dict[str, str]]:
    """Return the MEMORY.md index entries for the requesting user (and optionally a project)."""
    from deep_research_from_scratch.memory_namespace import (
        MemoryNamespace,
        resolve_memory_paths,
    )
    from deep_research_from_scratch.memory_tools import get_memory_root
    from deep_research_from_scratch.memory_store import ENTRYPOINT_NAME
    import re

    ns = MemoryNamespace(
        tenant_id=principal.tenant_id,
        user_id=str(principal.user_id or "unknown"),
        project_id=project_id,
    )
    paths = resolve_memory_paths(ns, memory_root=get_memory_root())
    dirs_to_scan = [paths.auto_dir]
    if paths.project_auto_dir:
        dirs_to_scan.append(paths.project_auto_dir)

    pointer_re = re.compile(r"^\s*-\s+\[([^\]]+)\]\(([^)]+)\)(?:\s+-\s+(.*))?$")

    def _read_entries() -> list[dict[str, str]]:
        # Blocking file I/O — called via asyncio.to_thread below.
        found: list[dict[str, str]] = []
        for memory_dir in dirs_to_scan:
            index_file = memory_dir / ENTRYPOINT_NAME
            if not index_file.exists():
                continue
            scope_label = "project" if memory_dir == paths.project_auto_dir else "user"
            for line in index_file.read_text(encoding="utf-8").splitlines():
                m = pointer_re.match(line)
                if m:
                    found.append({
                        "title": m.group(1),
                        "filename": m.group(2),
                        "hook": (m.group(3) or "").strip(),
                        "scope": scope_label,
                    })
        return found

    return await asyncio.to_thread(_read_entries)


@router.delete("/memories/{filename}")
async def delete_memory(
    filename: str,
    principal: Annotated[Principal, Depends(get_current_principal)],
    project_id: str | None = None,
) -> dict[str, str]:
    """Delete a named memory file and remove its pointer from MEMORY.md."""
    import re as _re
    from deep_research_from_scratch.memory_namespace import (
        MemoryNamespace,
        resolve_memory_paths,
    )
    from deep_research_from_scratch.memory_tools import get_memory_root
    from deep_research_from_scratch.memory_store import ENTRYPOINT_NAME

    # Sanitize filename — allow only safe characters
    safe_name = _re.sub(r"[^a-zA-Z0-9_\-\.]", "", filename)
    if not safe_name.endswith(".md"):
        safe_name += ".md"

    ns = MemoryNamespace(
        tenant_id=principal.tenant_id,
        user_id=str(principal.user_id or "unknown"),
        project_id=project_id,
    )
    paths = resolve_memory_paths(ns, memory_root=get_memory_root())
    memory_dir = paths.project_auto_dir if project_id and paths.project_auto_dir else paths.auto_dir

    target = memory_dir / safe_name
    index_file = memory_dir / ENTRYPOINT_NAME

    def _delete() -> None:
        # Blocking file I/O — called via asyncio.to_thread below.
        if target.exists():
            target.unlink()
        if index_file.exists():
            lines = index_file.read_text(encoding="utf-8").splitlines(keepends=True)
            filtered = [l for l in lines if safe_name not in l]
            index_file.write_text("".join(filtered), encoding="utf-8")

    # Serialize concurrent deletes against the same MEMORY.md index so a
    # read-filter-rewrite from one request can't clobber another's edit.
    async with _memory_index_locks[str(index_file)]:
        await asyncio.to_thread(_delete)

    return {"deleted": safe_name}


@router.get("/health")
async def health_v1() -> dict[str, str]:
    """Health check for v1 API."""
    return {"status": "healthy", "version": "v1"}
