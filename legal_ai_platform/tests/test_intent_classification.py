"""Tests for intent classification and routing."""

from __future__ import annotations

import json
from collections.abc import AsyncGenerator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from legal_ai_platform.agents.base.base_agent import BaseAgent
from legal_ai_platform.config import get_settings
from legal_ai_platform.container import PlatformContainer, reset_container
from legal_ai_platform.context.context_manager import ContextManager
from legal_ai_platform.context.query_rewriter import QueryRewriter
from legal_ai_platform.db.session import init_db
from legal_ai_platform.gateway.app import app
from legal_ai_platform.intent_classification import (
    IntentClassifier,
    IntentResult,
    RoutingEngine,
)
from legal_ai_platform.intent_classification.intent_classifier import (
    _looks_like_chat_summary,
    _looks_like_contract_review_request,
    _looks_like_summarization_request,
    _looks_like_topic_research_summary,
)
from legal_ai_platform.intent_classification.enums import RoutingDecision, UserIntent
from legal_ai_platform.intent_classification.routing_engine import (
    ROUTING_TO_TASK_TYPE,
    RoutingResult,
)
from legal_ai_platform.models.agent import AgentRequest, AgentResponse
from legal_ai_platform.observability.hooks import HookRegistry
from legal_ai_platform.orchestration.intent_orchestration import (
    OrchestrationFlow,
    _apply_summarization_override,
    build_agent_request,
)
from legal_ai_platform.orchestration.registry import AgentRegistry
from legal_ai_platform.response.strategy_selector import ResponseStrategy, ResponseStrategySelector


class MockLlmClient:
    """Minimal async LLM mock for classification and direct response."""

    def __init__(self, response: str | None = None) -> None:
        self.response = response or (
            '{"primary_intent": "LEGAL_RESEARCH", "confidence": 0.9, '
            '"reasoning": "Mock LLM", "requires_upload": false, '
            '"requires_web_retrieval": true, "agent_required": "LEGAL_RESEARCH"}'
        )
        self.direct_response = "Mens rea is the guilty mind required for criminal liability."

    async def call(self, prompt: str, *, model: str = "summarizer") -> str:
        if "Respond ONLY in JSON" in prompt:
            return self.response
        return self.direct_response


class TestIntentClassifier:
    """Test intent classification."""

    def setup_method(self) -> None:
        self.classifier = IntentClassifier(llm_client=None)

    def test_keyword_match_research(self) -> None:
        query = (
            "Research find search punishment penalty precedent case law "
            "judgment supreme court"
        )
        result = self.classifier._keyword_match(query)

        assert result is not None
        assert result.primary_intent == UserIntent.LEGAL_RESEARCH
        assert result.confidence > 0.80

    def test_keyword_match_contract(self) -> None:
        query = "Please review this vendor agreement"
        result = self.classifier._keyword_match(query)

        assert result is not None
        assert result.primary_intent == UserIntent.CONTRACT_REVIEW
        assert result.requires_upload is True

    def test_keyword_match_definition(self) -> None:
        query = "Define the definition of mens rea — what does this legal term mean under section 420"
        result = self.classifier._keyword_match(query)

        assert result is not None
        assert result.primary_intent == UserIntent.DEFINITION_LOOKUP
        assert result.confidence > 0.80

    def test_no_keyword_match(self) -> None:
        query = "Hello world foobar random"
        result = self.classifier._keyword_match(query)

        assert result is None

    @pytest.mark.asyncio
    async def test_classify_without_llm_returns_unclear(self) -> None:
        result = await self.classifier.classify("Hello world foobar random")
        assert result.primary_intent == UserIntent.UNCLEAR

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "greeting",
        ["hi", "Hi!", "hello", "Heyy", "good morning", "thanks", "who are you?"],
    )
    async def test_greeting_routes_to_direct_llm(self, greeting: str) -> None:
        result = await self.classifier.classify(greeting)
        assert result.primary_intent == UserIntent.GENERAL_LEGAL_INFO
        assert result.requires_web_retrieval is False
        assert result.agent_required is None

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "query",
        [
            "what route do you take for this, are you comparing this contract with policies from a knowledge base?",
            "how do you decide which agent to use",
            "what model are you built on",
        ],
    )
    async def test_meta_question_routes_to_direct_llm(self, query: str) -> None:
        """Questions about the assistant's own process must never hit LEGAL_RESEARCH."""
        result = await self.classifier.classify(query)
        assert result.primary_intent == UserIntent.GENERAL_LEGAL_INFO
        assert result.agent_required is None
        assert result.requires_web_retrieval is False

    def test_legal_question_starting_with_hi_is_not_smalltalk(self) -> None:
        # A real query that merely starts with a greeting word must not be
        # suppressed as small talk.
        from legal_ai_platform.intent_classification.intent_classifier import (
            _is_smalltalk,
        )

        assert _is_smalltalk("hi") is True
        assert (
            _is_smalltalk("Hi, what is the punishment for theft under BNS 303?")
            is False
        )

    @pytest.mark.asyncio
    async def test_ambiguous_question_defaults_to_research(self) -> None:
        # When the LLM returns UNCLEAR for a substantive question, the classifier
        # should default to legal research rather than surfacing "UNCLEAR".
        unclear_llm = MockLlmClient(
            response=(
                '{"primary_intent": "UNCLEAR", "confidence": 0.2, '
                '"reasoning": "not sure", "requires_upload": false, '
                '"requires_web_retrieval": false, "agent_required": null}'
            )
        )
        classifier = IntentClassifier(llm_client=unclear_llm)
        result = await classifier.classify("tell me about the Taj hotel attack")
        assert result.primary_intent == UserIntent.LEGAL_RESEARCH
        assert result.requires_web_retrieval is True

    @pytest.mark.asyncio
    async def test_summary_of_pdf_with_upload_is_doc_parsing(self) -> None:
        """UI bug: 'give me summary of this pdf' + attachment was routed to research."""
        result = await self.classifier.classify(
            "give me summary of this pdf",
            tenant_context={"uploaded_file": True},
        )
        assert result.primary_intent == UserIntent.DOC_PARSING
        assert result.requires_web_retrieval is False
        assert result.requires_upload is True

    def test_keyword_match_summary_of_this_pdf(self) -> None:
        result = self.classifier._keyword_match("give me summary of this pdf")
        assert result is not None
        assert result.primary_intent == UserIntent.DOC_PARSING

    @pytest.mark.asyncio
    async def test_summary_of_case_without_file_stays_research(self) -> None:
        """Bare 'summary of <topic>' without a file must not force DOC_PARSING."""
        research_llm = MockLlmClient(
            response=(
                '{"primary_intent": "LEGAL_RESEARCH", "confidence": 0.9, '
                '"reasoning": "case summary request", "requires_upload": false, '
                '"requires_web_retrieval": true, "agent_required": "LEGAL_RESEARCH"}'
            )
        )
        classifier = IntentClassifier(llm_client=research_llm)
        result = await classifier.classify("summary of the Sanjay Dutt case")
        assert result.primary_intent == UserIntent.LEGAL_RESEARCH


class TestSummarizationDetection:
    """Shared summarization phrase and guard helpers."""

    @pytest.mark.parametrize(
        "query",
        [
            "give me summary of this pdf",
            "tl;dr",
            "brief me on this document",
            "key points from the attached file",
            "gist of this contract",
            "summerize this",
            "sumarize this",
            "this",
            "the pdf",
            "i am talking about the pdf uploaded",
        ],
    )
    def test_document_summary_phrases_with_file(self, query: str) -> None:
        assert _looks_like_summarization_request(query, has_file=True) is True

    @pytest.mark.parametrize(
        "query",
        [
            "summarize our conversation",
            "recap our discussion",
            "what did we discuss",
            "summary of our conversation",
        ],
    )
    def test_chat_summary_phrases(self, query: str) -> None:
        assert _looks_like_chat_summary(query) is True
        assert _looks_like_summarization_request(query, has_history=True) is True

    @pytest.mark.parametrize(
        "query",
        [
            "summary of the Sanjay Dutt case",
            "summarize the Taj hotel attack case",
            "give me a summary of contract law in India",
        ],
    )
    def test_topic_research_summary_guard(self, query: str) -> None:
        assert _looks_like_topic_research_summary(query) is True
        assert _looks_like_summarization_request(query, has_file=False) is False

    def test_ui_mode_summary_flag(self) -> None:
        assert _looks_like_summarization_request(
            "hello",
            ui_mode="summary",
        ) is True

    @pytest.mark.parametrize(
        "query",
        [
            "review this contract according to the policy",
            "please review the attached agreement for compliance",
            "check this contract against our policy",
        ],
    )
    def test_review_verb_overrides_deictic_fallback(self, query: str) -> None:
        """'review this contract' must not collapse into a plain doc summary."""
        assert _looks_like_summarization_request(query, has_file=True) is False

    @pytest.mark.parametrize(
        "query",
        [
            "review this contract",
            "check this contract against our policy",
            "Do a full compliance review of this entire contract against our knowledge base policies. Flag any red flags or deviations.",
            "Flag red flags in this agreement vs our playbook",
        ],
    )
    def test_contract_review_detector(self, query: str) -> None:
        assert _looks_like_contract_review_request(query) is True
        assert _looks_like_summarization_request(query, has_file=True) is False

    @pytest.mark.asyncio
    async def test_compliance_kb_review_with_upload_is_contract_review(self) -> None:
        """Regression: 'knowledge base policies' must not steal to LEGAL_RESEARCH."""
        research_llm = MockLlmClient(
            response=(
                '{"primary_intent": "LEGAL_RESEARCH", "confidence": 0.95, '
                '"reasoning": "knowledge base policies implies research", '
                '"requires_upload": false, "requires_web_retrieval": true, '
                '"agent_required": "LEGAL_RESEARCH"}'
            )
        )
        classifier = IntentClassifier(llm_client=research_llm)
        result = await classifier.classify(
            "Do a full compliance review of this entire contract against our "
            "knowledge base policies. Flag any red flags or deviations.",
            tenant_context={"uploaded_file": True},
        )
        assert result.primary_intent == UserIntent.CONTRACT_REVIEW
        assert result.requires_upload is True
        assert result.requires_web_retrieval is False


class TestRoutingEngine:
    """Test routing decisions."""

    def setup_method(self) -> None:
        self.router = RoutingEngine(llm_client=None)

    def _intent(
        self,
        primary: UserIntent,
        *,
        requires_upload: bool = False,
        requires_web_retrieval: bool = False,
    ) -> IntentResult:
        return IntentResult(
            primary_intent=primary,
            secondary_intents=[],
            confidence=0.95,
            reasoning="Test",
            requires_upload=requires_upload,
            requires_web_retrieval=requires_web_retrieval,
            agent_required=primary if primary not in {
                UserIntent.GENERAL_LEGAL_INFO,
                UserIntent.DEFINITION_LOOKUP,
            } else None,
        )

    @pytest.mark.asyncio
    async def test_direct_llm_routing(self) -> None:
        intent = self._intent(UserIntent.DEFINITION_LOOKUP)
        result = await self.router.route(intent, "Define mens rea")

        assert result.decision == RoutingDecision.DIRECT_LLM
        assert result.web_retrieval_enabled is False
        assert result.timeout_seconds == 10

    @pytest.mark.asyncio
    async def test_research_agent_routing(self) -> None:
        intent = self._intent(
            UserIntent.LEGAL_RESEARCH,
            requires_web_retrieval=True,
        )
        result = await self.router.route(intent, "Research BNS theft")

        assert result.decision == RoutingDecision.RESEARCH_AGENT
        assert result.agent_name == "research"
        assert result.web_retrieval_enabled is True
        assert result.timeout_seconds == 45

    @pytest.mark.asyncio
    async def test_precondition_failure_contract(self) -> None:
        intent = self._intent(UserIntent.CONTRACT_REVIEW, requires_upload=True)
        result = await self.router.route(intent, "Review this contract", {})

        assert result.decision == RoutingDecision.CLARIFY_USER
        assert "upload" in result.reason.lower()

    def test_contract_review_agent_maps_to_registered_review_key(self) -> None:
        """ROUTING_TO_TASK_TYPE must point at the actually-registered 'review'
        agent (container.py), not the never-registered 'contract'."""
        assert ROUTING_TO_TASK_TYPE[RoutingDecision.CONTRACT_REVIEW_AGENT] == "review"

    @pytest.mark.asyncio
    async def test_contract_review_with_file_routes_to_review_agent(self) -> None:
        intent = self._intent(UserIntent.CONTRACT_REVIEW, requires_upload=True)
        result = await self.router.route(
            intent,
            "review this contract according to the policy",
            {"uploaded_file": True},
        )

        assert result.decision == RoutingDecision.CONTRACT_REVIEW_AGENT
        assert result.agent_name == "review"

    @pytest.mark.asyncio
    async def test_case_prep_with_file(self) -> None:
        intent = self._intent(UserIntent.CASE_PREPARATION, requires_upload=True)
        result = await self.router.route(
            intent,
            "Prepare my case",
            {"uploaded_file": True},
        )

        assert result.decision == RoutingDecision.CASE_PREPARATION_AGENT
        assert result.agent_name == "litigation"

    @pytest.mark.asyncio
    async def test_doc_parsing_without_file(self) -> None:
        intent = self._intent(UserIntent.DOC_PARSING, requires_upload=True)
        result = await self.router.route(intent, "Parse this document", {})

        assert result.decision == RoutingDecision.CLARIFY_USER
        assert "upload" in result.reason.lower()

    @pytest.mark.asyncio
    async def test_doc_parsing_with_file_routes_to_summary_agent(self) -> None:
        intent = self._intent(UserIntent.DOC_PARSING, requires_upload=True)
        result = await self.router.route(
            intent,
            "give me summary of this pdf",
            {"uploaded_file": True},
        )
        assert result.decision == RoutingDecision.DOC_PARSING_AGENT
        assert result.agent_name == "summary"

    @pytest.mark.asyncio
    async def test_doc_parsing_chat_summary_without_file_when_allowed(self) -> None:
        intent = self._intent(UserIntent.DOC_SUMMARIZATION, requires_upload=False)
        result = await self.router.route(
            intent,
            "summarize our conversation",
            {"allow_chat_summary": True, "conversation_history_available": True},
        )
        assert result.decision == RoutingDecision.DOC_PARSING_AGENT
        assert result.agent_name == "summary"

    @pytest.mark.asyncio
    async def test_conflict_check_without_parties(self) -> None:
        intent = self._intent(UserIntent.CONFLICT_CHECK)
        result = await self.router.route(intent, "Check conflict", {})

        assert result.decision == RoutingDecision.CLARIFY_USER
        assert "parties" in result.reason.lower()

    @pytest.mark.asyncio
    async def test_guardrails_drafting(self) -> None:
        intent = self._intent(UserIntent.PLEADING_DRAFT)
        result = await self.router.route(intent, "Draft a petition")

        assert result.decision == RoutingDecision.DRAFTING_AGENT
        assert result.guardrails_level == "strict"

    @pytest.mark.asyncio
    async def test_direct_llm_returns_response(self) -> None:
        router = RoutingEngine(llm_client=MockLlmClient())
        intent = self._intent(UserIntent.DEFINITION_LOOKUP)
        result = await router.route(intent, "Define mens rea")

        assert result.decision == RoutingDecision.DIRECT_LLM
        assert result.direct_response is not None
        assert len(result.direct_response) > 0

    @pytest.mark.asyncio
    async def test_meta_question_returns_direct_response_not_research(self) -> None:
        """A meta-question about the assistant must produce a direct reply,
        never reach RESEARCH_AGENT (which crashed on this class of query)."""
        router = RoutingEngine(llm_client=MockLlmClient())
        intent = self._intent(UserIntent.GENERAL_LEGAL_INFO)
        result = await router.route(
            intent,
            "what route do you take for this, are you comparing this contract "
            "with policies from a knowledge base?",
        )

        assert result.decision == RoutingDecision.DIRECT_LLM
        assert result.direct_response is not None
        assert len(result.direct_response) > 0


class _StubSummaryAgent(BaseAgent):
    agent_type = "summary"

    async def execute(self, request: AgentRequest) -> AgentResponse:
        return AgentResponse(
            agent=self.agent_type,
            task_type="summary",
            output=f"Summary for: {request.query}",
        )


class _StubResearchAgent(BaseAgent):
    agent_type = "research"

    async def execute(self, request: AgentRequest) -> AgentResponse:
        return AgentResponse(
            agent=self.agent_type,
            task_type="research",
            output=f"Report for: {request.query}",
        )


class _StubResearchSseAgent(_StubResearchAgent):
    async def execute_sse_stream(
        self, request: AgentRequest
    ) -> AsyncGenerator[dict[str, Any], None]:
        yield {"content": f"Stream report: {request.query}"}
        yield {"artifacts": {"research": {"report": f"Stream report: {request.query}"}}}


def _parse_sse_events(body: str) -> list[Any]:
    events: list[Any] = []
    for block in body.split("\n\n"):
        block = block.strip()
        if not block.startswith("data: "):
            continue
        payload = block[6:]
        if payload == "[DONE]":
            events.append("[DONE]")
        else:
            events.append(json.loads(payload))
    return events


@pytest.fixture
def v1_sse_client(monkeypatch, tmp_path):
    reset_container()
    db_path = tmp_path / "v1_intent_test.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_path}")
    monkeypatch.setenv("AUTH_REQUIRED", "false")
    get_settings.cache_clear()
    init_db(get_settings().database_url)
    registry = AgentRegistry()
    registry.register("research", _StubResearchSseAgent())
    container = PlatformContainer()
    container.registry = registry
    container.intent_flow = OrchestrationFlow(
        llm_client=None,
        registry=registry,
        hooks=container.hooks,
    )
    app.state.container = container
    yield TestClient(app)
    reset_container()
    get_settings.cache_clear()


class TestOrchestrationFlow:
    """End-to-end orchestration tests."""

    @pytest.mark.asyncio
    async def test_research_query_end_to_end(self) -> None:
        registry = AgentRegistry()
        registry.register("research", _StubResearchAgent())
        flow = OrchestrationFlow(
            llm_client=None,
            registry=registry,
            hooks=HookRegistry(),
        )

        result = await flow.process_query(
            query=(
                "Research find search punishment penalty precedent case law "
                "judgment supreme court for theft under BNS"
            ),
            session_id="test-session",
            tenant_id="tenant-1",
        )

        assert result["status"] == "success"
        assert result["path"] == "research"
        assert result["intent"] == "LEGAL_RESEARCH"
        assert "Report for:" in result["response"]

    @pytest.mark.asyncio
    async def test_direct_llm_path(self) -> None:
        registry = AgentRegistry()
        flow = OrchestrationFlow(
            llm_client=MockLlmClient(),
            registry=registry,
            hooks=HookRegistry(),
        )

        result = await flow.process_query(
            query=(
                "Define the definition of mens rea — what does this legal term "
                "mean under section 420"
            ),
            session_id="test-session",
            tenant_id="tenant-1",
        )

        assert result["status"] == "success"
        assert result["path"] == "direct_llm"
        assert result["response"]
        assert result["intent"] == "DEFINITION_LOOKUP"

    @pytest.mark.asyncio
    async def test_agent_not_found(self) -> None:
        flow = OrchestrationFlow(
            llm_client=None,
            registry=AgentRegistry(),
            hooks=HookRegistry(),
        )

        result = await flow.process_query(
            query=(
                "Research find search punishment penalty precedent case law "
                "judgment supreme court for theft under BNS"
            ),
            session_id="test-session",
            tenant_id="tenant-1",
        )

        assert result["status"] == "error"
        assert "not found" in result["message"]

    @pytest.mark.asyncio
    async def test_process_query_stream_research(self) -> None:
        registry = AgentRegistry()
        registry.register("research", _StubResearchSseAgent())
        flow = OrchestrationFlow(
            llm_client=None,
            registry=registry,
            hooks=HookRegistry(),
        )

        events: list[dict[str, Any]] = []
        async for event in flow.process_query_stream(
            query=(
                "Research find search punishment penalty precedent case law "
                "judgment supreme court for theft under BNS"
            ),
            session_id="test-session-stream",
            tenant_id="tenant-1",
        ):
            events.append(event)

        event_types = [e.get("event") for e in events if "event" in e]
        assert "intent_detected" in event_types
        assert "routing_decided" in event_types
        assert any("content" in e for e in events)
        assert any("artifacts" in e for e in events)

    @pytest.mark.asyncio
    async def test_follow_up_with_history_is_not_unclear(self) -> None:
        """Screenshot scenario: follow-up after property dispute conversation must not be UNCLEAR."""
        registry = AgentRegistry()
        registry.register("research", _StubResearchAgent())
        flow = OrchestrationFlow(
            llm_client=MockLlmClient(
                response=(
                    '{"primary_intent": "CASE_PREPARATION", "confidence": 0.85, '
                    '"reasoning": "Follow-up about case prep", "requires_upload": false, '
                    '"requires_web_retrieval": false, "agent_required": "CASE_PREPARATION"}'
                )
            ),
            registry=registry,
            hooks=HookRegistry(),
        )

        result = await flow.process_query(
            query="i am going to do that but please tell what else i will need",
            session_id="test-follow-up",
            tenant_id="tenant-1",
            conversation_history=[
                {"role": "user", "content": "help in preparing a case for property dispute case with my brother"},
                {"role": "assistant", "content": "Please upload your case documents (FIR, chargesheet, etc.)"},
            ],
        )

        # Must not be UNCLEAR — should route to an agent or direct path
        assert result.get("intent") != "UNCLEAR"

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "query",
        [
            "give me summary of this pdf",
            "tl;dr",
            "brief me on this",
        ],
    )
    async def test_file_summary_routes_to_summary_agent(self, query: str) -> None:
        registry = AgentRegistry()
        registry.register("summary", _StubSummaryAgent())
        flow = OrchestrationFlow(
            llm_client=MockLlmClient(
                response=(
                    '{"primary_intent": "LEGAL_RESEARCH", "confidence": 0.9, '
                    '"reasoning": "misclassified", "requires_upload": false, '
                    '"requires_web_retrieval": true, "agent_required": "LEGAL_RESEARCH"}'
                )
            ),
            registry=registry,
            hooks=HookRegistry(),
        )

        result = await flow.process_query(
            query=query,
            session_id="test-summary-file",
            tenant_id="tenant-1",
            uploaded_files=[{"filename": "contract.pdf", "content": "Party A agrees to pay Party B."}],
        )

        assert result["status"] == "success"
        assert result["path"] == "summary"
        assert result["intent"] == "DOC_PARSING"
        assert "Summary for:" in result["response"]

    @pytest.mark.asyncio
    async def test_chat_summary_routes_to_summary_agent(self) -> None:
        registry = AgentRegistry()
        registry.register("summary", _StubSummaryAgent())
        flow = OrchestrationFlow(
            llm_client=MockLlmClient(
                response=(
                    '{"primary_intent": "LEGAL_RESEARCH", "confidence": 0.9, '
                    '"reasoning": "misclassified", "requires_upload": false, '
                    '"requires_web_retrieval": true, "agent_required": "LEGAL_RESEARCH"}'
                )
            ),
            registry=registry,
            hooks=HookRegistry(),
        )

        result = await flow.process_query(
            query="summarize our conversation",
            session_id="test-chat-summary",
            tenant_id="tenant-1",
            conversation_history=[
                {"role": "user", "content": "What is bail under CrPC?"},
                {"role": "assistant", "content": "Bail is release from custody pending trial."},
            ],
        )

        assert result["status"] == "success"
        assert result["path"] == "summary"
        assert result["intent"] == "DOC_SUMMARIZATION"
        assert "Summary for:" in result["response"]

    @pytest.mark.asyncio
    async def test_topic_summary_stays_on_research(self) -> None:
        registry = AgentRegistry()
        registry.register("research", _StubResearchAgent())
        flow = OrchestrationFlow(
            llm_client=MockLlmClient(
                response=(
                    '{"primary_intent": "LEGAL_RESEARCH", "confidence": 0.9, '
                    '"reasoning": "case summary", "requires_upload": false, '
                    '"requires_web_retrieval": true, "agent_required": "LEGAL_RESEARCH"}'
                )
            ),
            registry=registry,
            hooks=HookRegistry(),
        )

        result = await flow.process_query(
            query="summary of the Sanjay Dutt case",
            session_id="test-topic-summary",
            tenant_id="tenant-1",
        )

        assert result["status"] == "success"
        assert result["path"] == "research"
        assert result["intent"] == "LEGAL_RESEARCH"

    @pytest.mark.asyncio
    async def test_summerize_typo_with_file_ignores_prior_chat_topic(self) -> None:
        """Typo + PDF must summarize the file, not rewrite into prior legal topic."""
        registry = AgentRegistry()
        registry.register("summary", _StubSummaryAgent())
        registry.register("research", _StubResearchAgent())
        flow = OrchestrationFlow(
            llm_client=MockLlmClient(
                response=(
                    '{"primary_intent": "LEGAL_RESEARCH", "confidence": 0.9, '
                    '"reasoning": "prior employment chat", "requires_upload": false, '
                    '"requires_web_retrieval": true, "agent_required": "LEGAL_RESEARCH"}'
                )
            ),
            registry=registry,
            hooks=HookRegistry(),
        )

        result = await flow.process_query(
            query="summerize this",
            session_id="test-typo-file",
            tenant_id="tenant-1",
            uploaded_files=[
                {
                    "filename": "Twelve-Factor-App.pdf",
                    "content": "The Twelve-Factor App methodology for SaaS.",
                }
            ],
            conversation_history=[
                {"role": "user", "content": "How can an employer terminate an employee in India?"},
                {
                    "role": "assistant",
                    "content": "Under the Industrial Disputes Act, 1947...",
                },
            ],
        )

        assert result["status"] == "success"
        assert result["path"] == "summary"
        assert result["intent"] == "DOC_PARSING"
        assert "Summary for:" in result["response"]
        assert "Industrial Disputes" not in result["response"]
        assert "Report for:" not in result["response"]


    @pytest.mark.asyncio
    async def test_file_stub_without_content_returns_clear_error(self) -> None:
        registry = AgentRegistry()
        registry.register("summary", _StubSummaryAgent())
        flow = OrchestrationFlow(
            llm_client=None,
            registry=registry,
            hooks=HookRegistry(),
        )

        result = await flow.process_query(
            query="give me summary of this pdf",
            session_id="test-empty-file",
            tenant_id="tenant-1",
            uploaded_files=[{"filename": "empty.pdf"}],
        )

        assert result["status"] == "error"
        assert result["path"] == "summary"
        assert result["intent"] == "DOC_PARSING"
        assert "extract readable text" in (result.get("response") or "").lower()
        assert result["path"] != "research"

    def test_apply_summarization_override_document(self) -> None:
        intent = IntentResult(
            primary_intent=UserIntent.LEGAL_RESEARCH,
            secondary_intents=[],
            confidence=0.9,
            reasoning="test",
            requires_upload=False,
            requires_web_retrieval=True,
            agent_required=UserIntent.LEGAL_RESEARCH,
        )
        route = RoutingResult(
            decision=RoutingDecision.RESEARCH_AGENT,
            agent_name="research",
            web_retrieval_enabled=True,
            guardrails_level="standard",
            timeout_seconds=45,
            reason="test",
        )
        new_intent, new_route = _apply_summarization_override(
            "tl;dr",
            {},
            [{"content": "Some contract text."}],
            None,
            intent,
            route,
        )
        assert new_intent.primary_intent == UserIntent.DOC_PARSING
        assert new_route.agent_name == "summary"
        assert new_route.web_retrieval_enabled is False

    def test_apply_summarization_override_leaves_contract_review_alone(self) -> None:
        """'review this contract' must not be redirected to SummaryAgent."""
        intent = IntentResult(
            primary_intent=UserIntent.CONTRACT_REVIEW,
            secondary_intents=[],
            confidence=0.9,
            reasoning="test",
            requires_upload=True,
            requires_web_retrieval=False,
            agent_required=UserIntent.CONTRACT_REVIEW,
        )
        route = RoutingResult(
            decision=RoutingDecision.CONTRACT_REVIEW_AGENT,
            agent_name="review",
            web_retrieval_enabled=False,
            guardrails_level="standard",
            timeout_seconds=60,
            reason="test",
        )
        new_intent, new_route = _apply_summarization_override(
            "review this contract according to the policy",
            {},
            [{"content": "Party A agrees to pay Party B."}],
            None,
            intent,
            route,
        )
        assert new_intent.primary_intent == UserIntent.CONTRACT_REVIEW
        assert new_route.decision == RoutingDecision.CONTRACT_REVIEW_AGENT
        assert new_route.agent_name == "review"

    def test_build_agent_request_populates_contract_text_for_review(self) -> None:
        """Review-lane agents read contract_text/contract_document_id, not content."""
        intent = IntentResult(
            primary_intent=UserIntent.CONTRACT_REVIEW,
            secondary_intents=[],
            confidence=0.9,
            reasoning="test",
            requires_upload=True,
            requires_web_retrieval=False,
            agent_required=UserIntent.CONTRACT_REVIEW,
        )
        route = RoutingResult(
            decision=RoutingDecision.CONTRACT_REVIEW_AGENT,
            agent_name="review",
            web_retrieval_enabled=False,
            guardrails_level="standard",
            timeout_seconds=60,
            reason="test",
        )
        request = build_agent_request(
            query="review this contract according to the policy",
            session_id="s1",
            tenant_id="t1",
            intent_result=intent,
            routing_result=route,
            research_type="normal",
            uploaded_files=[
                {"content": "Party A agrees to pay Party B.", "document_id": "doc-1"}
            ],
        )
        context = request.effective_context()
        assert context["contract_text"] == "Party A agrees to pay Party B."
        assert context["contract_document_id"] == "doc-1"

    def test_build_agent_request_doc_parsing_does_not_set_contract_text(self) -> None:
        """Non-review routes must keep using content/document_id, unchanged."""
        intent = IntentResult(
            primary_intent=UserIntent.DOC_PARSING,
            secondary_intents=[],
            confidence=0.9,
            reasoning="test",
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
            reason="test",
        )
        request = build_agent_request(
            query="summarize this pdf",
            session_id="s1",
            tenant_id="t1",
            intent_result=intent,
            routing_result=route,
            research_type="normal",
            uploaded_files=[{"content": "Some document text.", "document_id": "doc-2"}],
        )
        context = request.effective_context()
        assert context["content"] == "Some document text."
        assert context["document_id"] == "doc-2"
        assert "contract_text" not in context
        assert "contract_document_id" not in context

    def test_v1_sse_endpoint_streams_intent_then_agent(self, v1_sse_client) -> None:
        with v1_sse_client.stream(
            "POST",
            "/api/v1/query",
            json={
                "query": (
                    "Research find search punishment penalty precedent case law "
                    "judgment supreme court for theft under BNS"
                ),
                "session_id": "v1-sse-session",
            },
            headers={"Accept": "text/event-stream"},
        ) as response:
            assert response.status_code == 200
            assert response.headers["content-type"].startswith("text/event-stream")
            body = "".join(response.iter_text())

        events = _parse_sse_events(body)
        # Progress events (group_start/sub_step/group_end) may interleave —
        # assert on the intent/routing events' presence and relative order.
        typed = [e for e in events if isinstance(e, dict) and "event" in e]
        intent_events = [e for e in typed if e["event"] == "intent_detected"]
        routing_events = [e for e in typed if e["event"] == "routing_decided"]
        assert intent_events and intent_events[0]["intent"] == "LEGAL_RESEARCH"
        assert routing_events and routing_events[0]["agent"] == "research"
        assert typed.index(intent_events[0]) < typed.index(routing_events[0])
        assert any(
            isinstance(e, dict) and e.get("content", "").startswith("Stream report:")
            for e in events
        )
        assert events[-1] == "[DONE]"


# ── Context Manager Tests ──────────────────────────────────────────────────────


class TestContextManager:
    """Tests for ContextManager relevance scoring and follow-up detection."""

    def setup_method(self) -> None:
        self.cm = ContextManager()

    def test_empty_history_returns_no_follow_up(self) -> None:
        result = self.cm.process("What is section 302 IPC?", [])
        assert result.is_follow_up is False
        assert result.recent_messages == []

    def test_reference_term_detected_as_follow_up(self) -> None:
        history = [
            {"role": "user", "content": "Help me with my property dispute case"},
            {"role": "assistant", "content": "Please upload your documents."},
        ]
        result = self.cm.process("what else will I need?", history)
        assert result.is_follow_up is True
        assert "what else" in result.detected_references

    def test_short_query_with_history_is_follow_up(self) -> None:
        history = [
            {"role": "user", "content": "What is punishment for theft under BNS?"},
            {"role": "assistant", "content": "Under BNS Section 303, punishment is..."},
        ]
        # Short query with no distinct new legal topic
        result = self.cm.process("continue", history)
        assert result.is_follow_up is True

    def test_full_legal_query_with_history_is_not_follow_up(self) -> None:
        history = [
            {"role": "user", "content": "What is punishment for theft under BNS?"},
        ]
        # Clear standalone legal question — not a follow-up
        result = self.cm.process(
            "What is the limitation period for filing a civil suit in India?",
            history,
        )
        assert result.is_follow_up is False

    def test_relevance_scoring_prioritises_topic_matching_messages(self) -> None:
        history = [
            {"role": "user", "content": "What is the weather today?"},  # irrelevant
            {"role": "user", "content": "Help me prepare property dispute case documents"},  # relevant
        ]
        result = self.cm.process("property dispute documents needed", history)
        scores = result.relevance_scores
        # The property-related message (index 1) should score higher
        assert scores.get(1, 0) > scores.get(0, 0)

    def test_recent_messages_filtered_to_relevant(self) -> None:
        history = [
            {"role": "user", "content": "Tell me a joke"},
            {"role": "user", "content": "What is the weather?"},
            {"role": "user", "content": "Help me prepare property dispute court case"},
            {"role": "assistant", "content": "You will need FIR, evidence documents"},
        ]
        result = self.cm.process("what other property documents do I need?", history)
        contents = [m["content"] for m in result.recent_messages]
        # At least one property-related message should appear in recent_messages
        assert any("property" in c.lower() for c in contents)


class TestQueryRewriter:
    """Tests for QueryRewriter standalone query generation."""

    def setup_method(self) -> None:
        self.cm = ContextManager()

    @pytest.mark.asyncio
    async def test_no_rewrite_when_not_follow_up(self) -> None:
        rewriter = QueryRewriter(llm_client=None)
        context = self.cm.process("What is mens rea?", [])
        result = await rewriter.rewrite("What is mens rea?", context)
        assert result == "What is mens rea?"

    @pytest.mark.asyncio
    async def test_rewrite_fallback_without_llm(self) -> None:
        """Without an LLM, rewriter adds topic prefix as best-effort."""
        rewriter = QueryRewriter(llm_client=None)
        history = [
            {"role": "user", "content": "Help me with my property dispute case with my brother"},
        ]
        context = self.cm.process("what else will I need?", history)
        result = await rewriter.rewrite("what else will I need?", context)
        # Should include topic context from history
        assert "property" in result.lower() or "what else" in result.lower()

    @pytest.mark.asyncio
    async def test_rewrite_with_mock_llm(self) -> None:
        """With a mock LLM that returns a standalone question, rewriter uses it."""
        class _MockLlm:
            async def call(self, prompt: str, *, model: str = "") -> str:
                return "What documents do I need to prepare for a property dispute case in India?"

        rewriter = QueryRewriter(llm_client=_MockLlm())
        # Use history with keyword overlap so recent_messages is populated
        history = [
            {"role": "user", "content": "help me prepare property dispute case with my brother"},
            {"role": "assistant", "content": "You will need to upload case documents and evidence"},
        ]
        context = self.cm.process("need more guidance on property documents", history)
        result = await rewriter.rewrite("need more guidance on property documents", context)
        assert "property" in result.lower()


class TestIntentClassifierWithHistory:
    """Tests for context-aware intent classification."""

    def setup_method(self) -> None:
        self.classifier = IntentClassifier(llm_client=None)

    def test_detect_reference_terms_true(self) -> None:
        assert self.classifier._detect_reference_terms("what else will I need?") is True
        assert self.classifier._detect_reference_terms("continue with that") is True
        assert self.classifier._detect_reference_terms("elaborate on this") is True

    def test_detect_reference_terms_false(self) -> None:
        assert self.classifier._detect_reference_terms("What is punishment for theft under BNS?") is False
        assert self.classifier._detect_reference_terms("Define section 302 IPC") is False

    @pytest.mark.asyncio
    async def test_follow_up_with_case_prep_history_resolves_correctly(self) -> None:
        """Reference-term follow-up should resolve to CASE_PREPARATION via history fallback."""
        history = [
            {"role": "user", "content": "help me prepare for my property dispute court case with my brother"},
        ]
        result = await self.classifier.classify(
            "what else will I need?",
            conversation_history=history,
        )
        # With no LLM, falls back to history keyword match → CASE_PREPARATION
        assert result.primary_intent != UserIntent.UNCLEAR

    @pytest.mark.asyncio
    async def test_standalone_query_with_history_classified_normally(self) -> None:
        """A full legal question should be classified normally even with history present."""
        history = [{"role": "user", "content": "some prior conversation"}]
        result = await self.classifier.classify(
            "Research find judgment supreme court case law for theft under BNS",
            conversation_history=history,
        )
        assert result.primary_intent == UserIntent.LEGAL_RESEARCH


class TestResponseStrategySelector:
    """Tests for adaptive response strategy selection."""

    def setup_method(self) -> None:
        from legal_ai_platform.context.context_manager import ContextSummary
        self.selector = ResponseStrategySelector()
        self.empty_context = ContextSummary()
        self.follow_up_context = ContextSummary(
            is_follow_up=True,
            detected_references=["what else"],
            recent_messages=[{"role": "user", "content": "property dispute"}],
        )

    def _make_intent(self, name: str) -> IntentResult:
        return IntentResult(
            primary_intent=UserIntent[name],
            secondary_intents=[],
            confidence=0.9,
            reasoning="test",
            requires_upload=False,
            requires_web_retrieval=False,
            agent_required=None,
        )

    def test_research_intent_gets_research_strategy(self) -> None:
        config = self.selector.select(
            self._make_intent("LEGAL_RESEARCH"),
            "What is punishment for theft under BNS?",
            self.empty_context,
        )
        assert config.strategy == ResponseStrategy.RESEARCH
        assert config.max_length == "long"

    def test_definition_intent_gets_informational_strategy(self) -> None:
        config = self.selector.select(
            self._make_intent("DEFINITION_LOOKUP"),
            "Define mens rea",
            self.empty_context,
        )
        assert config.strategy == ResponseStrategy.INFORMATIONAL

    def test_follow_up_short_query_gets_conversational_strategy(self) -> None:
        # CASE_PREPARATION follow-ups are exceptions (stay PLANNING).
        # Use GENERAL_LEGAL_INFO to test the CONVERSATIONAL path.
        config = self.selector.select(
            self._make_intent("GENERAL_LEGAL_INFO"),
            "what else should I know?",
            self.follow_up_context,
        )
        assert config.strategy == ResponseStrategy.CONVERSATIONAL
        assert config.max_length == "short"

    def test_case_prep_follow_up_stays_planning(self) -> None:
        """Case prep follow-ups that are explicit about the task should remain PLANNING."""
        config = self.selector.select(
            self._make_intent("CASE_PREPARATION"),
            "help me prepare arguments for the property case",
            self.follow_up_context,
        )
        # Query is longer than 15 words threshold → not "short" → keeps PLANNING
        assert config.strategy == ResponseStrategy.PLANNING
