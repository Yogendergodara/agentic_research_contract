"""Intent-based orchestration flow for v1 API."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import AsyncGenerator
from typing import Any

from legal_ai_platform.context.context_manager import ContextManager, ContextSummary
from legal_ai_platform.context.query_rewriter import QueryRewriter
from legal_ai_platform.entity_resolution.service import EntityResolutionService
from legal_ai_platform.intent_classification.enums import RoutingDecision, UserIntent
from legal_ai_platform.intent_classification.intent_classifier import (
    IntentClassifier,
    IntentResult,
    _looks_like_summarization_request,
    _looks_like_topic_research_summary,
)
from legal_ai_platform.intent_classification.llm_client import LlmClient
from legal_ai_platform.intent_classification.routing_engine import (
    RoutingEngine,
    RoutingResult,
)
from legal_ai_platform.models.agent import AgentRequest
from legal_ai_platform.models.research import ResearchMode
from legal_ai_platform.observability.events import (
    Failure,
    IntentClassified,
    QueryCompleted,
    RoutingDecided,
)
from legal_ai_platform.observability.hooks import HookRegistry
from legal_ai_platform.orchestration.registry import AgentRegistry
from legal_ai_platform.response.strategy_selector import ResponseStrategySelector
from legal_ai_platform.session.service import SessionService
from legal_ai_platform.session.v1_contract_reuse import (
    is_contract_clause_qa_query,
    is_doc_deictic_query,
    is_session_contract_followup,
    is_whole_doc_summary_query,
    prepare_reuse_context,
)

logger = logging.getLogger(__name__)

# Keywords that indicate a substantive legal query. When any of these appear
# and the routing engine returns OUT_OF_SCOPE, we fall back to the research
# agent rather than refusing — the answer may be uncertain but the query is
# clearly within the legal domain.
_LEGAL_SIGNAL_WORDS = frozenset(
    {
        "law", "legal", "act", "section", "ipc", "bns", "bnss", "crpc", "court",
        "judge", "judgment", "petition", "fir", "bail", "charge", "evidence",
        "lawyer", "advocate", "contract", "clause", "notice", "rights", "liable",
        "liability", "damages", "injunction", "writ", "arbitration", "tribunal",
        "plaintiff", "defendant", "appeal", "statute", "ordinance", "regulation",
        "sebi", "rbi", "cci", "gst", "income tax", "property", "trademark",
        "copyright", "patent", "employment", "termination", "retrenchment",
    }
)


def _query_has_legal_signal(query: str) -> bool:
    """Return True when the query contains recognisable Indian legal vocabulary."""
    lower = query.lower()
    return any(word in lower for word in _LEGAL_SIGNAL_WORDS)


_EMPTY_DOCUMENT_TEXT_MESSAGE = (
    "I couldn't extract readable text from the uploaded file. "
    "It may be a scanned/image-only PDF, encrypted, or corrupted. "
    "Please upload a text-based PDF or DOCX, or paste the text you want summarized."
)

_AGENT_EMPTY_RESPONSE_MESSAGE = (
    "The request completed without producing a response. Please try again."
)


def _extract_uploaded_text(uploaded_files: list[Any] | None) -> str | None:
    """Pull plain text from v1 ``files`` payloads when the client embeds content."""
    if not uploaded_files:
        return None
    chunks: list[str] = []
    for item in uploaded_files:
        if isinstance(item, str) and item.strip():
            chunks.append(item.strip())
            continue
        if not isinstance(item, dict):
            continue
        for key in (
            "content",
            "text",
            "extracted_text",
            "document_text",
            "raw_text",
            "body",
        ):
            value = item.get(key)
            if isinstance(value, str) and value.strip():
                chunks.append(value.strip())
                break
    if not chunks:
        return None
    return "\n\n".join(chunks)


def _file_upload_missing_text(uploaded_files: list[Any] | None) -> bool:
    """True when the client sent a file stub but no extractable text body."""
    if not uploaded_files:
        return False
    return _extract_uploaded_text(uploaded_files) is None


def _agent_response_content(agent_response: Any) -> str:
    """Prefer agent output; fall back to error so SSE never goes blank."""
    output = getattr(agent_response, "output", None)
    if isinstance(output, str) and output.strip():
        return output
    error = getattr(agent_response, "error", None)
    if isinstance(error, str) and error.strip():
        return error
    return _AGENT_EMPTY_RESPONSE_MESSAGE


def _apply_summarization_override(
    query: str,
    ctx: dict[str, Any],
    uploaded_files: list[Any] | None,
    conversation_history: list[dict[str, Any]] | None,
    intent_result: IntentResult,
    routing_result: RoutingResult,
) -> tuple[IntentResult, RoutingResult]:
    """Force SummaryAgent when query is clearly a summarization request.

    Runs after intent classification and routing, before any agent executes.
    """
    has_file = bool(uploaded_files) or bool(_extract_uploaded_text(uploaded_files))
    has_history = bool(conversation_history)
    ui_mode = ctx.get("ui_mode")

    wants_summary = _looks_like_summarization_request(
        query,
        has_file=has_file,
        has_history=has_history,
        ui_mode=ui_mode,
    )
    if not wants_summary:
        return intent_result, routing_result

    if has_file:
        intent = IntentResult(
            primary_intent=UserIntent.DOC_PARSING,
            secondary_intents=[],
            confidence=0.96,
            reasoning="Orchestration gate: document summarization",
            requires_upload=True,
            requires_web_retrieval=False,
            agent_required=UserIntent.DOC_PARSING,
        )
        route = RoutingResult(
            decision=RoutingDecision.DOC_PARSING_AGENT,
            agent_name="summary",
            web_retrieval_enabled=False,
            guardrails_level="minimal",
            timeout_seconds=30,
            reason="Orchestration gate: document summary",
        )
        return intent, route

    if has_history and not _looks_like_topic_research_summary(query):
        intent = IntentResult(
            primary_intent=UserIntent.DOC_SUMMARIZATION,
            secondary_intents=[],
            confidence=0.94,
            reasoning="Orchestration gate: chat/conversation summarization",
            requires_upload=False,
            requires_web_retrieval=False,
            agent_required=UserIntent.DOC_SUMMARIZATION,
        )
        route = RoutingResult(
            decision=RoutingDecision.DOC_PARSING_AGENT,
            agent_name="summary",
            web_retrieval_enabled=False,
            guardrails_level="minimal",
            timeout_seconds=30,
            reason="Orchestration gate: chat summary",
        )
        return intent, route

    return intent_result, routing_result


def _apply_contract_reuse_routing(
    query: str,
    ctx: dict[str, Any],
    intent_result: IntentResult,
    routing_result: RoutingResult,
) -> tuple[IntentResult, RoutingResult]:
    """Route session-backed contract Q&A to Case 1; keep whole-doc asks on summary.

    Production rule: when a session holds contract text and the follow-up refers
    to that document, never leave the user on Research / OUT_OF_SCOPE solely
    because the word "contract" is a legal signal.
    """
    if not ctx.get("has_session_contract") and not ctx.get("session_contract_text"):
        return intent_result, routing_result

    if not is_session_contract_followup(query):
        return intent_result, routing_result

    # Whole-document summary / "explain the contract" → SummaryAgent with reused text.
    if is_whole_doc_summary_query(query) and not is_contract_clause_qa_query(query):
        intent = IntentResult(
            primary_intent=UserIntent.DOC_PARSING,
            secondary_intents=[],
            confidence=0.95,
            reasoning="Orchestration gate: session contract whole-doc summary",
            requires_upload=False,
            requires_web_retrieval=False,
            agent_required=UserIntent.DOC_PARSING,
        )
        route = RoutingResult(
            decision=RoutingDecision.DOC_PARSING_AGENT,
            agent_name="summary",
            web_retrieval_enabled=False,
            guardrails_level="minimal",
            timeout_seconds=30,
            reason="Orchestration gate: reused session contract summary",
        )
        return intent, route

    # Clause / definition / obligation Qs → Review Case 1 (contract_qa).
    # Also catch RESEARCH / OUT_OF_SCOPE / CLARIFY when deixis points at the doc.
    if is_contract_clause_qa_query(query) or (
        is_doc_deictic_query(query)
        and routing_result.decision
        in (
            RoutingDecision.CLARIFY_USER,
            RoutingDecision.DOC_PARSING_AGENT,
            RoutingDecision.RESEARCH_AGENT,
            RoutingDecision.OUT_OF_SCOPE,
        )
    ):
        intent = IntentResult(
            primary_intent=UserIntent.CONTRACT_REVIEW,
            secondary_intents=[],
            confidence=0.93,
            reasoning="Orchestration gate: session contract clause QA → Case 1",
            requires_upload=False,
            requires_web_retrieval=False,
            agent_required=UserIntent.CONTRACT_REVIEW,
        )
        route = RoutingResult(
            decision=RoutingDecision.CONTRACT_REVIEW_AGENT,
            agent_name="review",
            web_retrieval_enabled=False,
            guardrails_level="standard",
            timeout_seconds=60,
            reason="Orchestration gate: reused session contract → contract_qa",
        )
        logger.info(
            "route_case1_reuse session_id=%s query=%r",
            ctx.get("session_id"),
            (query or "")[:120],
        )
        return intent, route

    return intent_result, routing_result


def _divert_oos_research_when_session_contract(
    query: str,
    *,
    has_session_contract: bool,
    routing_result: RoutingResult,
) -> RoutingResult | None:
    """If OUT_OF_SCOPE would become Research via legal-signal, keep doc follow-ups on summary.

    Returns a replacement RoutingResult, or None to keep the caller's Research divert.
    """
    if not has_session_contract:
        return None
    if not is_session_contract_followup(query):
        return None
    if is_whole_doc_summary_query(query) and not is_contract_clause_qa_query(query):
        return RoutingResult(
            decision=RoutingDecision.DOC_PARSING_AGENT,
            agent_name="summary",
            web_retrieval_enabled=False,
            guardrails_level="minimal",
            timeout_seconds=30,
            reason="Session contract follow-up — summary instead of research OOS divert",
        )
    return RoutingResult(
        decision=RoutingDecision.CONTRACT_REVIEW_AGENT,
        agent_name="review",
        web_retrieval_enabled=False,
        guardrails_level="standard",
        timeout_seconds=60,
        reason="Session contract follow-up — contract_qa instead of research OOS divert",
    )

def build_agent_request(
    *,
    query: str,
    session_id: str | None,
    tenant_id: str | None,
    intent_result: IntentResult,
    routing_result: RoutingResult,
    research_type: str,
    conversation_history: list[dict[str, Any]] | None = None,
    response_strategy: str | None = None,
    response_max_length: str | None = None,
    response_required_sections: list[str] | None = None,
    original_query: str | None = None,
    resolved_entity: dict[str, Any] | None = None,
    uploaded_files: list[Any] | None = None,
    auth_token: str | None = None,
    session_contract_text: str | None = None,
    session_state: Any | None = None,
) -> AgentRequest:
    """Bridge routing output to the existing AgentRequest model."""
    mode = (
        ResearchMode(research_type)
        if research_type in ("normal", "deep")
        else ResearchMode.NORMAL
    )
    context: dict[str, Any] = {
        "primary_intent": intent_result.primary_intent.name,
        "confidence": intent_result.confidence,
        "web_retrieval_enabled": routing_result.web_retrieval_enabled,
        "guardrails_level": routing_result.guardrails_level,
        "timeout_seconds": routing_result.timeout_seconds,
        "original_query": original_query or query,
        "resolved_entity": resolved_entity,
        "uploaded_file": bool(uploaded_files) or bool(session_contract_text),
    }
    from legal_ai_platform.mcp.auth_context import get_outbound_auth_token

    effective_auth_token = auth_token or get_outbound_auth_token()
    if effective_auth_token:
        context["auth_token"] = effective_auth_token
    uploaded_text = _extract_uploaded_text(uploaded_files) or (
        (session_contract_text or "").strip() or None
    )
    if uploaded_text:
        context["content"] = uploaded_text
        context["source_type"] = "uploaded_document"
        for item in uploaded_files or []:
            if isinstance(item, dict) and item.get("document_id"):
                context["document_id"] = str(item["document_id"])
                break

    # Review-lane agents read contract_text/contract_document_id.
    if routing_result.decision == RoutingDecision.CONTRACT_REVIEW_AGENT:
        if uploaded_text:
            context["contract_text"] = uploaded_text
        for item in uploaded_files or []:
            if isinstance(item, dict) and item.get("document_id"):
                context["contract_document_id"] = str(item["document_id"])
                break

    # Attach platform session matter so ReviewRouter / ContractAgent can resolve text.
    if session_state is not None:
        try:
            context["session"] = session_state.to_context_dict()
        except Exception:  # noqa: BLE001
            pass

    return AgentRequest(
        query=query,
        session_id=session_id,
        tenant_id=tenant_id,
        contract_text=uploaded_text
        if routing_result.decision == RoutingDecision.CONTRACT_REVIEW_AGENT
        else None,
        mode=mode,
        context=context,
        conversation_history=conversation_history,
        response_strategy=response_strategy,
        response_max_length=response_max_length,
        response_required_sections=response_required_sections,
    )


class OrchestrationFlow:
    """Main orchestration: classify intent → route → execute."""

    def __init__(
        self,
        llm_client: LlmClient | None,
        registry: AgentRegistry,
        hooks: HookRegistry | None = None,
        context_manager: ContextManager | None = None,
        query_rewriter: QueryRewriter | None = None,
        strategy_selector: ResponseStrategySelector | None = None,
        entity_resolution: EntityResolutionService | None = None,
        retrieval_client: Any | None = None,
        session_service: SessionService | None = None,
        *,
        v1_session_contract_reuse_enabled: bool = True,
        v1_session_contract_max_chars: int = 80_000,
    ) -> None:
        self._llm_client = llm_client
        self.intent_classifier = IntentClassifier(llm_client)
        self.routing_engine = RoutingEngine(llm_client)
        self.registry = registry
        self.hooks = hooks or HookRegistry()
        self.context_manager = context_manager or ContextManager()
        self.query_rewriter = query_rewriter or QueryRewriter(llm_client)
        self.strategy_selector = strategy_selector or ResponseStrategySelector()
        self.entity_resolution = entity_resolution or EntityResolutionService()
        self._retrieval_client = retrieval_client
        self._session_service = session_service
        self._v1_session_contract_reuse_enabled = v1_session_contract_reuse_enabled
        self._v1_session_contract_max_chars = v1_session_contract_max_chars

    def _bootstrap_contract_reuse(
        self,
        *,
        query: str,
        session_id: str,
        tenant_id: str | None,
        uploaded_files: list[Any] | None,
        ctx: dict[str, Any],
    ) -> dict[str, Any]:
        uploaded_text = _extract_uploaded_text(uploaded_files)
        reuse = prepare_reuse_context(
            enabled=self._v1_session_contract_reuse_enabled,
            session_service=self._session_service,
            session_id=session_id,
            tenant_id=tenant_id,
            query=query,
            uploaded_files=uploaded_files,
            uploaded_text=uploaded_text,
            max_chars=self._v1_session_contract_max_chars,
        )
        ctx["has_session_contract"] = reuse["has_session_contract"]
        ctx["session_contract_text"] = reuse["session_contract_text"]
        ctx["reused_contract"] = reuse["reused_contract"]
        ctx["effective_uploaded_file"] = reuse["effective_uploaded_file"]
        if reuse["effective_uploaded_file"]:
            ctx["uploaded_file"] = True
        return reuse

    async def _resolve_entity(self, query: str) -> dict[str, Any] | None:
        resolved = await self.entity_resolution.resolve(
            query,
            retrieval_client=self._retrieval_client,
        )
        return EntityResolutionService.to_context_dict(resolved)

    async def process_query(
        self,
        query: str,
        session_id: str,
        tenant_id: str | None,
        uploaded_files: list[Any] | None = None,
        research_type: str = "normal",
        tenant_context: dict[str, Any] | None = None,
        conversation_history: list[dict[str, Any]] | None = None,
        auth_token: str | None = None,
    ) -> dict[str, Any]:
        """Process a user query through classify → route → execute."""
        start_time = time.time()

        ctx = dict(tenant_context or {})
        ctx.setdefault("tenant_id", tenant_id)
        ctx.setdefault("session_id", session_id)
        ctx.setdefault("uploaded_file", uploaded_files is not None and len(uploaded_files) > 0)
        ctx.setdefault("research_type", research_type)

        reuse = self._bootstrap_contract_reuse(
            query=query,
            session_id=session_id,
            tenant_id=tenant_id,
            uploaded_files=uploaded_files,
            ctx=ctx,
        )

        # Context pipeline: aggregate history → rewrite follow-ups
        history = conversation_history or []
        # A new file upload is a new task — never rewrite "summarize this" into
        # the previous chat topic (e.g. employment law → PDF summary).
        if uploaded_files:
            context_summary = ContextSummary(
                recent_messages=[],
                current_topic="",
                is_follow_up=False,
                detected_references=[],
                relevance_scores={},
                isolate_turn=True,
            )
            effective_query = query
        else:
            context_summary = self.context_manager.process(
                query,
                history,
                has_session_contract=bool(reuse.get("has_session_contract")),
            )
            effective_query = await self.query_rewriter.rewrite(query, context_summary)
        ctx["is_follow_up"] = context_summary.is_follow_up
        ctx["original_query"] = query
        ctx["query"] = effective_query
        ctx["isolate_turn"] = bool(getattr(context_summary, "isolate_turn", False))
        ctx["prior_user_query"] = getattr(context_summary, "prior_user_query", "") or ""
        ctx["conversation_history_available"] = bool(history)
        # When Track A isolation fires, do not pass full history into classifiers —
        # that re-anchors intent/entity resolution on the prior topic.
        classifier_history = (
            []
            if getattr(context_summary, "isolate_turn", False)
            else list(context_summary.recent_messages or history)
        )
        ctx["allow_chat_summary"] = (
            not ctx.get("uploaded_file")
            and bool(history)
            and _looks_like_summarization_request(
                effective_query,
                has_file=False,
                has_history=True,
                ui_mode=ctx.get("ui_mode"),
            )
            and not _looks_like_topic_research_summary(effective_query)
        )

        logger.info(
            "context_pipeline session_id=%s history_received=%d history_used=%d "
            "is_follow_up=%s uploaded_files=%s has_session_contract=%s "
            "original_query=%r effective_query=%r",
            session_id,
            len(history),
            len(context_summary.recent_messages),
            context_summary.is_follow_up,
            bool(uploaded_files),
            bool(reuse.get("has_session_contract")),
            (query or "")[:120],
            (effective_query or "")[:120],
        )
        try:
            from research_agent.context_audit import log_context_before_generation
            from research_agent.topic_validation import (
                extract_topic_lock,
                is_self_contained_new_topic,
            )

            log_context_before_generation(
                stage="intent_orchestration",
                query=effective_query,
                conversation_id=session_id,
                conversation_history=context_summary.recent_messages,
                extra={
                    "original_query": query,
                    "is_follow_up": context_summary.is_follow_up,
                    "self_contained": is_self_contained_new_topic(query),
                    "topic_lock": extract_topic_lock(query),
                    "current_topic": context_summary.current_topic,
                    "isolate_turn": ctx["isolate_turn"],
                },
            )
        except Exception:  # noqa: BLE001
            pass

        # Resolve the entity and classify intent concurrently — intent
        # classification does not depend on the resolved entity, so the parallel
        # gather removes one serial LLM round-trip from the pre-research window.
        resolved_entity, intent_result = await asyncio.gather(
            self._resolve_entity(effective_query),
            self.intent_classifier.classify(
                query=effective_query,
                tenant_context=ctx,
                conversation_history=classifier_history,
            ),
        )
        if resolved_entity:
            ctx["resolved_entity"] = resolved_entity

        self._emit_intent_classified(session_id, intent_result, start_time)

        routing_result = await self.routing_engine.route(
            intent_result=intent_result,
            query=effective_query,
            tenant_context=ctx,
            conversation_history=history,
        )

        self._emit_routing_decided(session_id, routing_result, start_time)

        intent_result, routing_result = _apply_summarization_override(
            effective_query,
            ctx,
            uploaded_files,
            history,
            intent_result,
            routing_result,
        )
        intent_result, routing_result = _apply_contract_reuse_routing(
            effective_query,
            ctx,
            intent_result,
            routing_result,
        )

        # Select response strategy based on intent + context
        response_config = self.strategy_selector.select(
            intent_result, effective_query, context_summary
        )

        result = await self._execute(
            query=effective_query,
            session_id=session_id,
            tenant_id=tenant_id,
            uploaded_files=uploaded_files,
            research_type=research_type,
            intent_result=intent_result,
            routing_result=routing_result,
            start_time=start_time,
            conversation_history=context_summary.recent_messages,
            response_strategy=response_config.strategy.value,
            response_max_length=response_config.max_length,
            response_required_sections=response_config.required_sections,
            original_query=query,
            resolved_entity=resolved_entity,
            auth_token=auth_token,
            session_contract_text=reuse.get("session_contract_text"),
            session_state=reuse.get("session_state"),
        )

        self.hooks.emit(
            QueryCompleted(
                session_id=session_id,
                path=result.get("path", routing_result.decision.value),
                status=result.get("status", ""),
                intent=intent_result.primary_intent.name,
                total_time_ms=int((time.time() - start_time) * 1000),
            )
        )

        return result

    async def process_query_stream(
        self,
        query: str,
        session_id: str,
        tenant_id: str | None,
        uploaded_files: list[Any] | None = None,
        research_type: str = "normal",
        tenant_context: dict[str, Any] | None = None,
        conversation_history: list[dict[str, Any]] | None = None,
        auth_token: str | None = None,
    ) -> AsyncGenerator[dict[str, Any], None]:
        """Stream intent detection → routing → agent response as SSE payload dicts."""
        start_time = time.time()
        path = ""
        status = "success"

        ctx = dict(tenant_context or {})
        ctx.setdefault("tenant_id", tenant_id)
        ctx.setdefault("session_id", session_id)
        ctx.setdefault("uploaded_file", uploaded_files is not None and len(uploaded_files) > 0)
        ctx.setdefault("research_type", research_type)

        # Open a progress group immediately so the UI shows an active step right
        # away instead of a silent "Starting research…" spinner while pre-flight
        # (rewrite → entity resolution → intent → routing) runs.
        yield {
            "event": "group_start",
            "group_id": "prepare",
            "group_title": "Understanding your request",
            "group_icon": "think",
            "timestamp_ms": int(time.time() * 1000),
        }

        reuse = self._bootstrap_contract_reuse(
            query=query,
            session_id=session_id,
            tenant_id=tenant_id,
            uploaded_files=uploaded_files,
            ctx=ctx,
        )

        # Context pipeline: aggregate history → rewrite follow-ups
        history = conversation_history or []
        # A new file upload is a new task — never rewrite "summarize this" into
        # the previous chat topic (e.g. employment law → PDF summary).
        if uploaded_files:
            context_summary = ContextSummary(
                recent_messages=[],
                current_topic="",
                is_follow_up=False,
                detected_references=[],
                relevance_scores={},
            )
            effective_query = query
        else:
            context_summary = self.context_manager.process(
                query,
                history,
                has_session_contract=bool(reuse.get("has_session_contract")),
            )
            effective_query = await self.query_rewriter.rewrite(query, context_summary)
        ctx["is_follow_up"] = context_summary.is_follow_up
        ctx["original_query"] = query
        ctx["query"] = effective_query
        ctx["isolate_turn"] = bool(getattr(context_summary, "isolate_turn", False))
        ctx["prior_user_query"] = getattr(context_summary, "prior_user_query", "") or ""
        ctx["conversation_history_available"] = bool(history)
        classifier_history = (
            []
            if getattr(context_summary, "isolate_turn", False)
            else list(context_summary.recent_messages or history)
        )
        ctx["allow_chat_summary"] = (
            not ctx.get("uploaded_file")
            and bool(history)
            and _looks_like_summarization_request(
                effective_query,
                has_file=False,
                has_history=True,
                ui_mode=ctx.get("ui_mode"),
            )
            and not _looks_like_topic_research_summary(effective_query)
        )

        logger.info(
            "context_pipeline session_id=%s history_received=%d history_used=%d "
            "is_follow_up=%s uploaded_files=%s has_session_contract=%s "
            "original_query=%r effective_query=%r",
            session_id,
            len(history),
            len(context_summary.recent_messages),
            context_summary.is_follow_up,
            bool(uploaded_files),
            bool(reuse.get("has_session_contract")),
            (query or "")[:120],
            (effective_query or "")[:120],
        )
        try:
            from research_agent.context_audit import log_context_before_generation
            from research_agent.topic_validation import (
                extract_topic_lock,
                is_self_contained_new_topic,
            )

            log_context_before_generation(
                stage="intent_orchestration_stream",
                query=effective_query,
                conversation_id=session_id,
                conversation_history=context_summary.recent_messages,
                extra={
                    "original_query": query,
                    "is_follow_up": context_summary.is_follow_up,
                    "self_contained": is_self_contained_new_topic(query),
                    "topic_lock": extract_topic_lock(query),
                    "current_topic": context_summary.current_topic,
                },
            )
        except Exception:  # noqa: BLE001
            pass

        try:
            # Stage 1: classify intent first and stream it immediately; entity
            # resolution runs in parallel but must not block the UI progress step.
            entity_task = asyncio.create_task(self._resolve_entity(effective_query))
            intent_result = await self.intent_classifier.classify(
                query=effective_query,
                tenant_context=ctx,
                conversation_history=classifier_history,
            )
            self._emit_intent_classified(session_id, intent_result, start_time)

            yield {
                "event": "intent_detected",
                "intent": intent_result.primary_intent.name,
                "confidence": round(intent_result.confidence, 3),
                "reasoning": intent_result.reasoning,
            }
            yield {
                "event": "sub_step",
                "group_id": "prepare",
                "sub_icon": "think",
                "sub_text": f"Detected intent: {intent_result.primary_intent.name.replace('_', ' ').title()}",
                "timestamp_ms": int(time.time() * 1000),
            }

            # Entity resolution is best-effort pre-flight — never block routing on
            # a slow/unreachable LLM entity call (common for statute queries).
            try:
                resolved_entity = await asyncio.wait_for(entity_task, timeout=3.0)
            except TimeoutError:
                logger.warning(
                    "entity resolution timed out session_id=%s — continuing without entity",
                    session_id,
                )
                resolved_entity = None
            if resolved_entity:
                ctx["resolved_entity"] = resolved_entity

            # Stage 2: route
            routing_result = await self.routing_engine.route(
                intent_result=intent_result,
                query=effective_query,
                tenant_context=ctx,
                conversation_history=history,
            )
            self._emit_routing_decided(session_id, routing_result, start_time)

            intent_result, routing_result = _apply_summarization_override(
                effective_query,
                ctx,
                uploaded_files,
                history,
                intent_result,
                routing_result,
            )
            intent_result, routing_result = _apply_contract_reuse_routing(
                effective_query,
                ctx,
                intent_result,
                routing_result,
            )

            # Select response strategy
            response_config = self.strategy_selector.select(
                intent_result, effective_query, context_summary
            )

            yield {
                "event": "routing_decided",
                "decision": routing_result.decision.value,
                "agent": routing_result.agent_name,
            }
            yield {
                "event": "group_end",
                "group_id": "prepare",
                "group_summary": "Request understood",
                "timestamp_ms": int(time.time() * 1000),
            }

            path = routing_result.decision.value
            if routing_result.agent_name:
                path = routing_result.agent_name

            # Stage 3: execute based on routing decision
            if routing_result.decision == RoutingDecision.DIRECT_LLM:
                path = "direct_llm"
                yield {"content": routing_result.direct_response or ""}
                return

            if routing_result.decision == RoutingDecision.CLARIFY_USER:
                status = "clarification_needed"
                yield {"content": routing_result.reason}
                return

            if routing_result.decision == RoutingDecision.OUT_OF_SCOPE:
                # If the query contains legal vocabulary, attempt research rather
                # than refusing — the system should flag uncertainty in the answer,
                # not gate the user entirely (detect-don't-gate).
                # Exception: session already holds a contract and the user is
                # asking about that document — never divert to Research (Art. 372 bug).
                diverted = _divert_oos_research_when_session_contract(
                    query,
                    has_session_contract=bool(
                        reuse.get("has_session_contract")
                        or reuse.get("session_contract_text")
                    ),
                    routing_result=routing_result,
                )
                if diverted is not None:
                    routing_result = diverted
                elif _query_has_legal_signal(query):
                    routing_result = RoutingResult(
                        decision=RoutingDecision.RESEARCH_AGENT,
                        agent_name="research",
                        web_retrieval_enabled=True,
                        guardrails_level="standard",
                        timeout_seconds=45,
                        reason="Legal signal detected — routing to research instead of refusing",
                    )
                else:
                    status = "out_of_scope"
                    yield {"content": "This query is outside the scope of legal assistance."}
                    return

            agent_name = routing_result.agent_name
            if not agent_name:
                status = "error"
                yield {"content": f"Agent for '{routing_result.decision.value}' is not configured."}
                return

            agent = self.registry.get(agent_name)
            if agent is None:
                status = "error"
                yield {"content": f"Agent '{agent_name}' is not available."}
                return

            if (
                routing_result.decision == RoutingDecision.DOC_PARSING_AGENT
                and _file_upload_missing_text(uploaded_files)
                and not reuse.get("session_contract_text")
            ):
                status = "error"
                yield {"content": _EMPTY_DOCUMENT_TEXT_MESSAGE}
                return

            if routing_result.decision == RoutingDecision.RESEARCH_AGENT:
                yield {
                    "event": "group_start",
                    "group_id": "research",
                    "group_title": "Researching your question",
                    "group_icon": "search",
                    "timestamp_ms": int(time.time() * 1000),
                }

            request = build_agent_request(
                query=effective_query,
                session_id=session_id,
                tenant_id=tenant_id,
                intent_result=intent_result,
                routing_result=routing_result,
                research_type=research_type,
                conversation_history=context_summary.recent_messages,
                response_strategy=response_config.strategy.value,
                response_max_length=response_config.max_length,
                response_required_sections=response_config.required_sections,
                original_query=query,
                resolved_entity=resolved_entity,
                uploaded_files=uploaded_files,
                auth_token=auth_token,
                session_contract_text=reuse.get("session_contract_text"),
                session_state=reuse.get("session_state"),
            )

            execute_sse = getattr(agent, "execute_sse_stream", None)
            try:
                if execute_sse is not None:
                    async for event in execute_sse(request):
                        if event:
                            yield event
                        await asyncio.sleep(0)
                else:
                    yield {"event": "sub_step", "sub_text": "Processing your query…"}
                    await asyncio.sleep(0)
                    agent_response = await agent.execute(request)
                    content = _agent_response_content(agent_response)
                    if not getattr(agent_response, "success", True) or not (
                        isinstance(agent_response.output, str) and agent_response.output.strip()
                    ):
                        status = "error"
                    yield {"content": content}
                    if agent_response.artifacts:
                        yield {"artifacts": agent_response.artifacts}
            except Exception as exc:
                status = "error"
                self.hooks.emit(
                    Failure(
                        operation="intent_orchestration.stream",
                        error=str(exc),
                        recoverable=False,
                    )
                )
                logger.exception("agent stream failed agent=%s", agent_name)
                from research_agent.output_sanitizer import GRACEFUL_ERROR_MESSAGE

                yield {"content": GRACEFUL_ERROR_MESSAGE}
        finally:
            self.hooks.emit(
                QueryCompleted(
                    session_id=session_id,
                    path=path or "unknown",
                    status=status,
                    intent=intent_result.primary_intent.name
                    if "intent_result" in locals()
                    else "",
                    total_time_ms=int((time.time() - start_time) * 1000),
                )
            )

    async def _execute(
        self,
        *,
        query: str,
        session_id: str,
        tenant_id: str | None,
        uploaded_files: list[Any] | None,
        research_type: str,
        intent_result: IntentResult,
        routing_result: RoutingResult,
        start_time: float,
        conversation_history: list[dict[str, Any]] | None = None,
        response_strategy: str | None = None,
        response_max_length: str | None = None,
        response_required_sections: list[str] | None = None,
        original_query: str | None = None,
        resolved_entity: dict[str, Any] | None = None,
        auth_token: str | None = None,
        session_contract_text: str | None = None,
        session_state: Any | None = None,
    ) -> dict[str, Any]:
        """Execute routing decision and return v1 response dict."""
        elapsed_ms = lambda: int((time.time() - start_time) * 1000)

        if routing_result.decision == RoutingDecision.DIRECT_LLM:
            return {
                "status": "success",
                "path": "direct_llm",
                "response": routing_result.direct_response,
                "execution_time_ms": elapsed_ms(),
                "intent": intent_result.primary_intent.name,
            }

        if routing_result.decision == RoutingDecision.CLARIFY_USER:
            return {
                "status": "clarification_needed",
                "message": routing_result.reason,
                "execution_time_ms": elapsed_ms(),
            }

        if routing_result.decision == RoutingDecision.OUT_OF_SCOPE:
            diverted = _divert_oos_research_when_session_contract(
                query,
                has_session_contract=bool((session_contract_text or "").strip()),
                routing_result=routing_result,
            )
            if diverted is not None:
                routing_result = diverted
            elif _query_has_legal_signal(query):
                routing_result = RoutingResult(
                    decision=RoutingDecision.RESEARCH_AGENT,
                    agent_name="research",
                    web_retrieval_enabled=True,
                    guardrails_level="standard",
                    timeout_seconds=45,
                    reason="Legal signal detected — routing to research instead of refusing",
                )
            else:
                return {
                    "status": "out_of_scope",
                    "message": "This query is outside the scope of legal assistance.",
                    "execution_time_ms": elapsed_ms(),
                }

        agent_name = routing_result.agent_name
        if not agent_name:
            return {
                "status": "error",
                "message": f"Agent for decision '{routing_result.decision.value}' not configured",
                "execution_time_ms": elapsed_ms(),
            }

        agent = self.registry.get(agent_name)
        if agent is None:
            return {
                "status": "error",
                "message": f"Agent '{agent_name}' not found",
                "execution_time_ms": elapsed_ms(),
            }

        if (
            routing_result.decision == RoutingDecision.DOC_PARSING_AGENT
            and _file_upload_missing_text(uploaded_files)
            and not (session_contract_text or "").strip()
        ):
            return {
                "status": "error",
                "path": agent_name,
                "message": _EMPTY_DOCUMENT_TEXT_MESSAGE,
                "response": _EMPTY_DOCUMENT_TEXT_MESSAGE,
                "execution_time_ms": elapsed_ms(),
                "intent": intent_result.primary_intent.name,
            }

        request = build_agent_request(
            query=query,
            session_id=session_id,
            tenant_id=tenant_id,
            intent_result=intent_result,
            routing_result=routing_result,
            research_type=research_type,
            conversation_history=conversation_history,
            response_strategy=response_strategy,
            response_max_length=response_max_length,
            response_required_sections=response_required_sections,
            original_query=original_query,
            resolved_entity=resolved_entity,
            uploaded_files=uploaded_files,
            auth_token=auth_token,
            session_contract_text=session_contract_text,
            session_state=session_state,
        )

        try:
            agent_response = await agent.execute(request)
        except Exception as exc:
            self.hooks.emit(
                Failure(
                    operation="intent_orchestration.execute",
                    error=str(exc),
                    recoverable=False,
                )
            )
            logger.exception("agent execute failed agent=%s", agent_name)
            return {
                "status": "error",
                "message": str(exc),
                "execution_time_ms": elapsed_ms(),
            }

        content = _agent_response_content(agent_response)
        if not getattr(agent_response, "success", True):
            return {
                "status": "error",
                "path": agent_name,
                "message": content,
                "response": content,
                "execution_time_ms": elapsed_ms(),
                "intent": intent_result.primary_intent.name,
            }

        return {
            "status": "success",
            "path": agent_name,
            "response": content,
            "execution_time_ms": elapsed_ms(),
            "intent": intent_result.primary_intent.name,
        }

    def _emit_intent_classified(
        self,
        session_id: str,
        intent_result: IntentResult,
        start_time: float,
    ) -> None:
        self.hooks.emit(
            IntentClassified(
                session_id=session_id,
                intent=intent_result.primary_intent.name,
                confidence=intent_result.confidence,
                reasoning=intent_result.reasoning,
                metadata={"timestamp_ms": int((time.time() - start_time) * 1000)},
            )
        )

    def _emit_routing_decided(
        self,
        session_id: str,
        routing_result: RoutingResult,
        start_time: float,
    ) -> None:
        self.hooks.emit(
            RoutingDecided(
                session_id=session_id,
                decision=routing_result.decision.value,
                web_retrieval=routing_result.web_retrieval_enabled,
                guardrails=routing_result.guardrails_level,
                timeout_seconds=routing_result.timeout_seconds,
                metadata={"timestamp_ms": int((time.time() - start_time) * 1000)},
            )
        )
