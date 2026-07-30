"""Dependency injection composition root.

Architecture:
    Client → POST /query (API Gateway) → QueryOrchestrator → AgentRegistry → Agents
                                                                  ↓
                                                    RetrievalMCPClient / DocumentMCPClient
"""

from __future__ import annotations

import logging
import os

from pathlib import Path

import httpx

from legal_ai_platform.agents.contracts.contract_agent import ContractAgent
from legal_ai_platform.agents.contracts.qa_llm import HttpContractQaLLM
from legal_ai_platform.agents.research.research_agent import ResearchAgent
from legal_ai_platform.agents.review.adhoc_test_agent import AdhocTestAgent
from legal_ai_platform.agents.review.review_agent import ReviewAgent
from legal_ai_platform.agents.review.scoped_compare_llm import HttpScopedCompareLLM
from legal_ai_platform.agents.review.scoped_locate_llm import HttpScopedLocateLLM
from legal_ai_platform.agents.review.scoped_review_agent import ScopedReviewAgent
from legal_ai_platform.agents.summary.summary_agent import SummaryAgent
from legal_ai_platform.config import PlatformSettings, get_settings
from legal_ai_platform.context.context_manager import ContextManager
from legal_ai_platform.context.query_rewriter import QueryRewriter
from legal_ai_platform.entity_resolution.service import EntityResolutionService
from legal_ai_platform.intent_classification.llm_client import LangChainLlmClient
from legal_ai_platform.mcp.document_client import DocumentMCPClient
from legal_ai_platform.mcp.reasoning_client import ReasoningMCPClient
from legal_ai_platform.mcp.retrieval_client import RetrievalMCPClient
from legal_ai_platform.observability.hooks import HookRegistry
from legal_ai_platform.observability.metrics import MetricsHook
from legal_ai_platform.orchestration.classifier import TaskClassifier
from legal_ai_platform.orchestration.intent_orchestration import OrchestrationFlow
from legal_ai_platform.orchestration.orchestrator import QueryOrchestrator
from legal_ai_platform.orchestration.registry import AgentRegistry
from legal_ai_platform.response.strategy_selector import ResponseStrategySelector
from legal_ai_platform.review_orch import FixedIntentLLM, HttpIntentLLM, ReviewMode, ReviewRouter
from legal_ai_platform.session import SessionFileStore, SessionPostgresStore, SessionService
from legal_ai_platform.session.memory_bridge import MemoryBridge
from legal_ai_platform.session.memory_postgres import PostgresMemoryStore
from legal_ai_platform.session.fact_extraction import BackgroundFactExtractionScheduler
from legal_ai_platform.session.semantic_facts import SemanticFactsStore
from legal_ai_platform.session.store import SessionStore

from research_agent.mcp_client import (
    RetrievalMCPClient as ResearchRetrievalClient,
    set_retrieval_client,
)

logger = logging.getLogger(__name__)


class PlatformContainer:
    """Wires all platform dependencies via constructor injection."""

    def __init__(self, settings: PlatformSettings | None = None) -> None:
        # .env is loaded at package import (see legal_ai_platform/__init__.py)
        # so LLM credentials reach model_config before models are constructed.
        self.settings = settings or get_settings()
        os.environ.setdefault("RETRIEVAL_SERVER_URL", self.settings.retrieval_server_url)
        os.environ.setdefault("DOCUMENT_SERVER_URL", self.settings.document_server_url)
        os.environ.setdefault("REASONING_SERVER_URL", self.settings.reasoning_server_url)
        self.hooks = HookRegistry()
        self.metrics = MetricsHook()
        self.hooks.register(self.metrics)
        # Configured timeout is respected as-is (previously floored to 60s,
        # which silently overrode a shorter admin-configured timeout).
        retrieval_timeout = float(self.settings.retrieval_timeout_seconds)
        # Raw client for the research graph (returns dict hits from /tools/search).
        # Pools its own httpx.AsyncClient internally, keyed by event loop —
        # safe across both the uvicorn request loop and the research
        # retrieval bridge's background loop.
        research_retrieval_client = ResearchRetrievalClient(
            base_url=self.settings.retrieval_server_url,
            timeout_seconds=retrieval_timeout,
            max_retries=self.settings.retrieval_max_retries,
        )
        self._research_retrieval_client = research_retrieval_client
        set_retrieval_client(research_retrieval_client)
        # Platform wrapper normalizes hits to RetrievalResult for gateway/intent flows.
        # Also self-pools (same base class as research_retrieval_client).
        self.retrieval_client = RetrievalMCPClient(
            base_url=self.settings.retrieval_server_url,
            timeout_seconds=retrieval_timeout,
            max_retries=self.settings.retrieval_max_retries,
            hooks=self.hooks,
        )
        # document_client / reasoning_client only ever run on the single,
        # stable uvicorn event loop (no background bridge), so each gets one
        # long-lived pooled httpx.AsyncClient instead of paying a fresh
        # TCP/TLS handshake per MCP call.
        self._document_http_client = httpx.AsyncClient(
            timeout=httpx.Timeout(self.settings.document_timeout_seconds),
            limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
        )
        self.document_client = DocumentMCPClient(
            base_url=self.settings.document_server_url,
            timeout_seconds=self.settings.document_timeout_seconds,
            max_retries=self.settings.document_max_retries,
            hooks=self.hooks,
            http_client=self._document_http_client,
        )
        self._reasoning_http_client = httpx.AsyncClient(
            timeout=httpx.Timeout(self.settings.reasoning_timeout_seconds),
            limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
        )
        self.reasoning_client = ReasoningMCPClient(
            base_url=self.settings.reasoning_server_url,
            timeout_seconds=self.settings.reasoning_timeout_seconds,
            max_retries=self.settings.reasoning_max_retries,
            hooks=self.hooks,
            http_client=self._reasoning_http_client,
        )
        self.registry = AgentRegistry()
        session_store = self._build_session_store()
        memory_bridge = self._build_memory_bridge()
        fact_extraction = self._build_fact_extraction()
        self.session_service = SessionService(
            session_store,
            memory_bridge=memory_bridge,
            transcript_limit=self.settings.session_transcript_max_turns,
            platform_owns_session=self.settings.platform_owns_session,
            delete_legacy_research_files=self.settings.session_delete_legacy_research_files,
            fact_extraction=fact_extraction,
        )
        self._register_agents()
        self.classifier = TaskClassifier()
        self.orchestrator = QueryOrchestrator(
            registry=self.registry,
            classifier=self.classifier,
            hooks=self.hooks,
            session_service=self.session_service,
        )
        logger.info(
            "registered agents=%s retrieval_url=%s reasoning_url=%s",
            self.registry.list_task_types(),
            self.settings.retrieval_server_url,
            self.settings.reasoning_server_url,
        )
        self.llm_client = LangChainLlmClient()
        self.context_manager = ContextManager()
        self.query_rewriter = QueryRewriter(llm_client=self.llm_client)
        self.strategy_selector = ResponseStrategySelector()
        self.entity_resolution = EntityResolutionService()
        self.intent_flow = OrchestrationFlow(
            llm_client=self.llm_client,
            registry=self.registry,
            hooks=self.hooks,
            context_manager=self.context_manager,
            query_rewriter=self.query_rewriter,
            strategy_selector=self.strategy_selector,
            entity_resolution=self.entity_resolution,
            retrieval_client=self.retrieval_client,
            session_service=self.session_service,
            v1_session_contract_reuse_enabled=self.settings.v1_session_contract_reuse_enabled,
            v1_session_contract_max_chars=self.settings.v1_session_contract_max_chars,
        )

    def _register_agents(self) -> None:
        """Register all available agents. Future agents are added here."""
        research_agent = ResearchAgent(
            retrieval_client=self.retrieval_client,
            hooks=self.hooks,
            timeout_seconds=self.settings.agent_timeout_seconds,
        )
        self.registry.register("research", research_agent)
        # Same orch hook ("review"): ReviewRouter sits on it; Case 2 = ReviewAgent.
        review_engine = ReviewAgent(
            document_client=self.document_client,
            retrieval_client=self.retrieval_client,
            strict_success_on_incomplete=self.settings.review_strict_success_on_incomplete,
            hooks=self.hooks,
        )
        contract_agent = ContractAgent(
            qa_llm=HttpContractQaLLM(
                base_url=self.settings.contract_qa_llm_base_url,
                model=self.settings.contract_qa_llm_model,
                timeout_seconds=self.settings.contract_qa_llm_timeout_seconds,
                max_retries=self.settings.review_llm_retry_max,
                backoff_base_seconds=self.settings.review_llm_retry_backoff_base_seconds,
                backoff_max_seconds=self.settings.review_llm_retry_backoff_max_seconds,
            ),
            max_contract_chars=self.settings.contract_qa_max_contract_chars,
            history_turns=self.settings.contract_qa_history_turns,
            history_max_chars=self.settings.contract_qa_history_max_chars,
            memory_max_chars=self.settings.contract_qa_memory_max_chars,
            strict_success=self.settings.contract_qa_strict_success,
            hooks=self.hooks,
        )
        adhoc_agent = AdhocTestAgent(
            review_agent=review_engine,
            document_client=self.document_client,
            sync_timeout=self.settings.document_sync_timeout_seconds,
            health_gate_enabled=self.settings.adhoc_mcp_health_gate_enabled,
            health_timeout_seconds=self.settings.document_mcp_health_timeout_seconds,
            hooks=self.hooks,
        )
        scoped_model = (
            self.settings.scoped_check_llm_model or self.settings.contract_qa_llm_model
        )
        scoped_base_url = (
            self.settings.scoped_check_llm_base_url or self.settings.contract_qa_llm_base_url
        )
        scoped_timeout = (
            self.settings.scoped_check_llm_timeout_seconds
            if self.settings.scoped_check_llm_timeout_seconds is not None
            else self.settings.contract_qa_llm_timeout_seconds
        )
        scoped_max_chars = (
            self.settings.scoped_check_max_contract_chars
            if self.settings.scoped_check_max_contract_chars is not None
            else self.settings.contract_qa_max_contract_chars
        )
        scoped_agent = ScopedReviewAgent(
            document_client=self.document_client,
            locate_llm=HttpScopedLocateLLM(
                base_url=scoped_base_url,
                model=scoped_model,
                timeout_seconds=scoped_timeout,
            ),
            compare_llm=HttpScopedCompareLLM(
                base_url=scoped_base_url,
                model=scoped_model,
                timeout_seconds=scoped_timeout,
            ),
            max_contract_chars=scoped_max_chars,
            top_k=self.settings.scoped_check_top_k,
            hit_text_max=self.settings.scoped_check_hit_text_chars,
            hit_preview_max=self.settings.scoped_check_hit_preview_chars,
            quote_query_chars=self.settings.scoped_check_quote_query_chars,
            min_score_ratio=self.settings.scoped_check_min_score_ratio,
            min_score_abs=self.settings.scoped_check_min_score_abs,
            fts_fallback_enabled=self.settings.scoped_check_fts_fallback_enabled,
            history_turns=self.settings.scoped_check_history_turns,
            sync_timeout=self.settings.document_sync_timeout_seconds,
            hooks=self.hooks,
        )
        review_router = ReviewRouter(
            case1_agent=contract_agent,
            case2_agent=review_engine,
            case3_agent=scoped_agent,
            case4_agent=adhoc_agent,
            intent_llm=self._build_review_intent_llm(),
            hooks=self.hooks,
        )
        self.registry.register("review", review_router)
        summary_agent = SummaryAgent(
            reasoning_client=self.reasoning_client,
            document_client=self.document_client,
            hooks=self.hooks,
        )
        self.registry.register("summary", summary_agent)

    def _build_review_intent_llm(self) -> FixedIntentLLM | HttpIntentLLM:
        """Small LLM for Case 1–4 intent; FixedIntentLLM when intent LLM disabled."""
        settings = self.settings
        fallback: ReviewMode = settings.review_intent_fallback_mode  # type: ignore[assignment]
        if not settings.review_intent_llm_enabled:
            return FixedIntentLLM(mode=fallback, reason="intent_llm_disabled")
        return HttpIntentLLM(
            base_url=settings.review_intent_llm_base_url,
            model=settings.review_intent_llm_model,
            timeout_seconds=settings.review_intent_llm_timeout_seconds,
            fallback_mode=fallback,
            fail_closed=settings.review_intent_fail_closed,
            max_retries=settings.review_llm_retry_max,
            backoff_base_seconds=settings.review_llm_retry_backoff_base_seconds,
            backoff_max_seconds=settings.review_llm_retry_backoff_max_seconds,
        )

    def _require_database_url(self) -> str:
        database_url = self.settings.database_url
        if not database_url:
            raise ValueError("DATABASE_URL is required for postgres session/memory backends")
        return database_url

    def _build_session_store(self) -> SessionStore:
        if self.settings.session_store_backend == "postgres":
            return SessionPostgresStore(
                self._require_database_url(),
                load_limit=self.settings.session_transcript_load_limit,
            )
        session_dir = Path(self.settings.platform_session_dir)
        return SessionFileStore(session_dir)

    def _build_memory_bridge(self) -> MemoryBridge | None:
        if not self.settings.platform_owns_long_term_memory:
            return None
        max_hits = self.settings.session_memory_max_hits
        if self.settings.memory_store_backend == "postgres":
            return MemoryBridge(
                postgres_store=PostgresMemoryStore(self._require_database_url()),
                max_hits=max_hits,
            )
        return MemoryBridge(self.retrieval_client, max_hits=max_hits)

    def _build_fact_extraction(self) -> BackgroundFactExtractionScheduler | None:
        if self.settings.session_store_backend != "postgres":
            return None
        try:
            database_url = self._require_database_url()
        except ValueError:
            return None
        return BackgroundFactExtractionScheduler(
            self.reasoning_client,
            SemanticFactsStore(database_url),
        )

    async def shutdown(self) -> None:
        """Clean up resources on application shutdown."""
        logger.info("shutting down platform container")
        await self.retrieval_client.close()
        await self._research_retrieval_client.close()
        await self.document_client.close()
        await self.reasoning_client.close()
        # document_client/reasoning_client treat an injected http_client as
        # caller-owned (see BaseMCPClient.close docstring) — the container
        # built them, so the container closes them.
        await self._document_http_client.aclose()
        await self._reasoning_http_client.aclose()


_container: PlatformContainer | None = None


def get_container() -> PlatformContainer:
    """Return the singleton platform container."""
    global _container  # noqa: PLW0603
    if _container is None:
        _container = PlatformContainer()
    return _container


def reset_container() -> None:
    """Reset the singleton container (for testing)."""
    global _container  # noqa: PLW0603
    from research_agent.mcp_client import reset_retrieval_client

    _container = None
    reset_retrieval_client()
