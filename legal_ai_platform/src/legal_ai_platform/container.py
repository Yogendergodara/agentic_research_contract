"""Dependency injection composition root.

Architecture:
    Client → API Gateway → QueryOrchestrator → AgentRegistry → Agents
                                                          ↓
                                              RetrievalMCPClient → Retrieval Server
"""

from __future__ import annotations

import logging
import os

from legal_ai_platform.agents.research.research_agent import ResearchAgent
from legal_ai_platform.config import PlatformSettings, get_settings
from legal_ai_platform.context.context_manager import ContextManager
from legal_ai_platform.context.query_rewriter import QueryRewriter
from legal_ai_platform.entity_resolution.service import EntityResolutionService
from legal_ai_platform.intent_classification.llm_client import LangChainLlmClient
from legal_ai_platform.mcp.retrieval_client import RetrievalMCPClient
from legal_ai_platform.observability.hooks import HookRegistry
from legal_ai_platform.orchestration.classifier import TaskClassifier
from legal_ai_platform.orchestration.intent_orchestration import OrchestrationFlow
from legal_ai_platform.orchestration.orchestrator import QueryOrchestrator
from legal_ai_platform.orchestration.registry import AgentRegistry
from legal_ai_platform.response.strategy_selector import ResponseStrategySelector

from deep_research_from_scratch.mcp_client import (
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
        self.hooks = HookRegistry()
        retrieval_timeout = max(60.0, float(self.settings.retrieval_timeout_seconds))
        # Raw client for the research graph (returns dict hits from /tools/search).
        research_retrieval_client = ResearchRetrievalClient(
            base_url=self.settings.retrieval_server_url,
            timeout_seconds=retrieval_timeout,
            max_retries=self.settings.retrieval_max_retries,
        )
        self._research_retrieval_client = research_retrieval_client
        set_retrieval_client(research_retrieval_client)
        # Platform wrapper normalizes hits to RetrievalResult for gateway/intent flows.
        self.retrieval_client = RetrievalMCPClient(
            base_url=self.settings.retrieval_server_url,
            timeout_seconds=retrieval_timeout,
            max_retries=self.settings.retrieval_max_retries,
            hooks=self.hooks,
        )
        self.registry = AgentRegistry()
        self._register_agents()
        self.classifier = TaskClassifier()
        self.orchestrator = QueryOrchestrator(
            registry=self.registry,
            classifier=self.classifier,
            hooks=self.hooks,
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
        )

    def _register_agents(self) -> None:
        """Register all available agents. Future agents are added here."""
        research_agent = ResearchAgent(
            retrieval_client=self.retrieval_client,
            hooks=self.hooks,
            timeout_seconds=self.settings.agent_timeout_seconds,
        )
        self.registry.register("research", research_agent)
        logger.info(
            "registered agents=%s retrieval_url=%s",
            self.registry.list_task_types(),
            self.settings.retrieval_server_url,
        )

    async def shutdown(self) -> None:
        """Clean up resources on application shutdown."""
        logger.info("shutting down platform container")
        await self.retrieval_client.close()
        await self._research_retrieval_client.close()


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
    from deep_research_from_scratch.mcp_client import reset_retrieval_client

    _container = None
    reset_retrieval_client()
