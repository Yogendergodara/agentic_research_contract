"""Summary agent — routes chat/document/raw text through reasoning-mcp."""

from __future__ import annotations

import logging
from typing import Any
from uuid import UUID

from document_core.schemas.chunk import ListSectionsRequest

from legal_ai_platform.agents.base.base_agent import BaseAgent
from legal_ai_platform.mcp.document_client import DocumentMCPClient
from legal_ai_platform.mcp.reasoning_client import ReasoningMCPClient
from legal_ai_platform.models.agent import AgentRequest, AgentResponse
from legal_ai_platform.observability.hooks import HookRegistry

logger = logging.getLogger(__name__)


def _format_chat_history(turns: list[dict[str, str]]) -> str:
    lines: list[str] = []
    for turn in turns:
        role = str(turn.get("role") or "user").strip() or "user"
        content = str(turn.get("content") or "").strip()
        if content:
            lines.append(f"{role}: {content}")
    return "\n".join(lines)


class SummaryAgent(BaseAgent):
    """Summarize chat history, uploaded documents, or raw text via reasoning-mcp."""

    agent_type = "summary"

    def __init__(
        self,
        reasoning_client: ReasoningMCPClient,
        document_client: DocumentMCPClient | None = None,
        hooks: HookRegistry | None = None,
    ) -> None:
        super().__init__(hooks=hooks)
        self.reasoning_client = reasoning_client
        self.document_client = document_client

    async def execute(self, request: AgentRequest) -> AgentResponse:
        ctx = request.effective_context()
        length = _resolve_length(ctx, request.query)
        focus = _resolve_focus(ctx, request.query)
        source_type, content = await self._resolve_content(request, ctx)

        if not content.strip():
            if ctx.get("uploaded_file"):
                error = (
                    "I couldn't extract readable text from the uploaded file. "
                    "It may be a scanned/image-only PDF, encrypted, or corrupted. "
                    "Please upload a text-based PDF or DOCX, or paste the text "
                    "you want summarized."
                )
            else:
                error = (
                    "No content to summarize. Provide conversation history, "
                    "raw text in context.content, contract_text, or a document_id."
                )
            return AgentResponse(
                agent=self.agent_type,
                task_type="summary",
                success=False,
                error=error,
                session_id=request.session_id,
            )

        try:
            result = await self.reasoning_client.summarize(
                content,
                source_type=source_type,  # type: ignore[arg-type]
                length=length,  # type: ignore[arg-type]
                focus=focus,
            )
        except Exception:  # noqa: BLE001
            logger.exception("summary_agent_failed")
            return AgentResponse(
                agent=self.agent_type,
                task_type="summary",
                success=False,
                error=(
                    "Summarization is temporarily unavailable. Please try again "
                    "in a moment — if the problem persists, try a shorter "
                    "document or contact support."
                ),
                session_id=request.session_id,
            )

        summary = str(result.get("summary") or "").strip()
        key_points = result.get("key_points") or []
        if isinstance(key_points, list) and key_points:
            bullets = "\n".join(f"- {point}" for point in key_points if str(point).strip())
            output = f"{summary}\n\nKey points:\n{bullets}" if summary else bullets
        else:
            output = summary

        # Summaries skip the research graph and its in-graph sanitizer — scrub
        # metadata/infra leaks here before the text reaches the user.
        from research_agent.output_sanitizer import sanitize_output

        output = sanitize_output(output)

        return AgentResponse(
            agent=self.agent_type,
            task_type="summary",
            output=output,
            artifacts={
                "summary": summary,
                "key_points": key_points,
                "model_used": result.get("model_used"),
                "tokens_used": result.get("tokens_used"),
                "latency_ms": result.get("latency_ms"),
                "source_type": source_type,
                "length": length,
                "focus": focus,
                "request_id": result.get("request_id"),
            },
            session_id=request.session_id,
        )

    async def _resolve_content(
        self,
        request: AgentRequest,
        ctx: dict[str, Any],
    ) -> tuple[str, str]:
        explicit_type = ctx.get("source_type")
        content = (
            ctx.get("content")
            or ctx.get("raw_text")
            or ctx.get("document_text")
            or request.contract_text
            or ""
        )
        if content:
            source_type = str(explicit_type or "raw_text")
            if source_type not in {"chat_history", "uploaded_document", "raw_text"}:
                source_type = "raw_text"
            if request.contract_text and not ctx.get("content") and not ctx.get("raw_text"):
                source_type = "uploaded_document"
            return source_type, str(content)

        # A file was attached for this turn — never fall back to prior chat
        # history (that reuses the previous topic instead of the PDF).
        if ctx.get("uploaded_file"):
            document_id = (
                ctx.get("document_id")
                or ctx.get("contract_document_id")
                or request.contract_document_id
            )
            tenant_id = request.tenant_id or ctx.get("tenant_id")
            if document_id and tenant_id and self.document_client is not None:
                text = await self._load_document_text(str(tenant_id), str(document_id))
                if text:
                    return "uploaded_document", text
            query = (request.query or "").strip()
            marker = "Document context:"
            if marker in query:
                _, _, doc_part = query.partition(marker)
                doc_part = doc_part.strip()
                if doc_part:
                    return "uploaded_document", doc_part
            return str(explicit_type or "uploaded_document"), ""

        history = request.conversation_history or []
        if not history:
            session = ctx.get("session") or {}
            transcript = session.get("transcript_recent") or []
            if isinstance(transcript, list) and transcript:
                history = [
                    {
                        "role": str(item.get("role") or "user"),
                        "content": str(item.get("content") or ""),
                    }
                    for item in transcript
                    if isinstance(item, dict)
                ]
        if history:
            return "chat_history", _format_chat_history(history)

        document_id = (
            ctx.get("document_id")
            or ctx.get("contract_document_id")
            or request.contract_document_id
        )
        tenant_id = request.tenant_id or ctx.get("tenant_id")
        if document_id and tenant_id and self.document_client is not None:
            text = await self._load_document_text(str(tenant_id), str(document_id))
            if text:
                return "uploaded_document", text

        # Legacy Java clients appended "Document context:\n..." into the query.
        query = (request.query or "").strip()
        marker = "Document context:"
        if marker in query:
            _, _, doc_part = query.partition(marker)
            doc_part = doc_part.strip()
            if doc_part:
                return "uploaded_document", doc_part

        # Last resort: treat the query itself as text to summarize if it looks long.
        if len(query) >= 200:
            return "raw_text", query

        return str(explicit_type or "raw_text"), ""

    async def _load_document_text(self, tenant_id: str, document_id: str) -> str:
        assert self.document_client is not None
        try:
            sections = await self.document_client.list_sections(
                ListSectionsRequest(
                    tenant_id=tenant_id,
                    document_id=UUID(document_id),
                )
            )
        except Exception:  # noqa: BLE001
            logger.exception(
                "summary_agent_document_load_failed document_id=%s", document_id
            )
            return ""

        parts: list[str] = []
        for section in sections:
            text = getattr(section, "text", None) or getattr(section, "content", None) or ""
            text = str(text).strip()
            if text:
                parts.append(text)
        return "\n\n".join(parts)


def _resolve_length(ctx: dict[str, Any], query: str) -> str:
    length = str(ctx.get("length") or "").strip().lower()
    if length in {"brief", "detailed"}:
        return length
    q = (query or "").lower()
    if any(token in q for token in ("detailed", "in detail", "comprehensive", "thorough")):
        return "detailed"
    return "brief"


def _resolve_focus(ctx: dict[str, Any], query: str) -> str | None:
    focus = ctx.get("focus")
    if isinstance(focus, str) and focus.strip():
        return focus.strip()
    # Keep focus optional; do not force the whole user query as focus.
    return None
