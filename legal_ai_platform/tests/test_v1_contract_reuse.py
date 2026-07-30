"""Persist & reuse uploaded contracts on v1 chat (no re-upload)."""

from __future__ import annotations

import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from legal_ai_platform.context.context_manager import ContextManager
from legal_ai_platform.intent_classification.enums import RoutingDecision, UserIntent
from legal_ai_platform.intent_classification.intent_classifier import IntentResult
from legal_ai_platform.intent_classification.routing_engine import RoutingResult
from legal_ai_platform.orchestration.intent_orchestration import (
    _apply_contract_reuse_routing,
    build_agent_request,
)
from legal_ai_platform.session import SessionFileStore, SessionService
from legal_ai_platform.session.v1_contract_reuse import (
    is_contract_clause_qa_query,
    is_doc_deictic_query,
    is_whole_doc_summary_query,
    prepare_reuse_context,
)
from research_agent.topic_validation import (
    is_document_deictic_followup,
    should_isolate_turn,
)


NDA_BODY = (
    "MUTUAL NON-DISCLOSURE AGREEMENT\n\n"
    "1. Confidential Information means all non-public business, technical, "
    "and financial information disclosed by either party, including customer lists, "
    "pricing, and source code.\n"
    "2. Each Receiving Party shall protect Confidential Information with reasonable care."
)


@pytest.fixture
def session_service() -> SessionService:
    tmp = Path(tempfile.mkdtemp())
    return SessionService(SessionFileStore(tmp))


def test_deixis_includes_agreement():
    assert is_doc_deictic_query("What information is confidential under this agreement?")
    assert is_document_deictic_followup(
        "What information is confidential under this agreement?"
    )


def test_explain_followups_with_typos_stay_on_doc():
    """Production bug: explain the/his contract (typos) must not fall through to Research."""
    from legal_ai_platform.session.v1_contract_reuse import is_session_contract_followup

    assert is_whole_doc_summary_query("explain this contract")
    assert is_whole_doc_summary_query("explain the contract")
    assert is_whole_doc_summary_query("explain hihs contract")
    assert is_whole_doc_summary_query("explain the conrtact not article?")
    assert is_whole_doc_summary_query("see this contract")
    assert is_session_contract_followup("explain the contract not article?")
    assert is_session_contract_followup("explain hihs contract")
    # Statute research must still win when not pointing at an uploaded doc.
    assert not is_session_contract_followup("What is Article 372 of the Constitution?")
    assert not is_session_contract_followup("explain Indian contract law")


def test_clause_qa_vs_whole_doc_summary():
    assert is_whole_doc_summary_query("What is this contract?")
    assert not is_contract_clause_qa_query("What is this contract?")
    assert is_contract_clause_qa_query(
        "What information is confidential under this agreement?"
    )


def test_route_explain_the_contract_not_article_to_summary():
    intent = IntentResult(
        primary_intent=UserIntent.LEGAL_RESEARCH,
        secondary_intents=[],
        confidence=0.5,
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
        reason="legal signal",
    )
    ctx = {"has_session_contract": True, "session_contract_text": NDA_BODY}
    for query in (
        "explain the contract not article?",
        "explain hihs contract",
        "explain the conrtact",
        "explain this contract",
    ):
        new_intent, new_route = _apply_contract_reuse_routing(query, ctx, intent, route)
        assert new_intent.primary_intent == UserIntent.DOC_PARSING, query
        assert new_route.agent_name == "summary", query


def test_oos_divert_prefers_summary_with_session_contract():
    from legal_ai_platform.orchestration.intent_orchestration import (
        _divert_oos_research_when_session_contract,
    )

    oos = RoutingResult(
        decision=RoutingDecision.OUT_OF_SCOPE,
        agent_name=None,
        web_retrieval_enabled=False,
        guardrails_level="minimal",
        timeout_seconds=10,
        reason="oos",
    )
    diverted = _divert_oos_research_when_session_contract(
        "explain the contract not article?",
        has_session_contract=True,
        routing_result=oos,
    )
    assert diverted is not None
    assert diverted.agent_name == "summary"
    assert (
        _divert_oos_research_when_session_contract(
            "explain the contract",
            has_session_contract=False,
            routing_result=oos,
        )
        is None
    )


def test_persist_on_upload_and_reuse_on_followup(session_service: SessionService):
    session_id = "nda-chat-1"
    tenant_id = "tenant-a"
    files = [{"filename": "NDA.docx", "text": NDA_BODY}]

    turn1 = prepare_reuse_context(
        enabled=True,
        session_service=session_service,
        session_id=session_id,
        tenant_id=tenant_id,
        query="What is this contract?",
        uploaded_files=files,
        uploaded_text=NDA_BODY,
        max_chars=80_000,
    )
    assert turn1["has_session_contract"] is True
    assert turn1["session_contract_text"] == NDA_BODY
    assert turn1["reused_contract"] is False

    turn2 = prepare_reuse_context(
        enabled=True,
        session_service=session_service,
        session_id=session_id,
        tenant_id=tenant_id,
        query="What information is confidential under this agreement?",
        uploaded_files=None,
        uploaded_text=None,
        max_chars=80_000,
    )
    assert turn2["has_session_contract"] is True
    assert turn2["session_contract_text"] == NDA_BODY
    assert turn2["reused_contract"] is True
    assert turn2["effective_uploaded_file"] is True


def test_feature_flag_disables_reuse(session_service: SessionService):
    prepare_reuse_context(
        enabled=True,
        session_service=session_service,
        session_id="s1",
        tenant_id="t1",
        query="summarize",
        uploaded_files=[{"filename": "a.docx"}],
        uploaded_text=NDA_BODY,
        max_chars=80_000,
    )
    disabled = prepare_reuse_context(
        enabled=False,
        session_service=session_service,
        session_id="s1",
        tenant_id="t1",
        query="What is confidential under this agreement?",
        uploaded_files=None,
        uploaded_text=None,
        max_chars=80_000,
    )
    assert disabled["has_session_contract"] is False
    assert disabled["session_contract_text"] is None


def test_tenant_isolation(session_service: SessionService):
    prepare_reuse_context(
        enabled=True,
        session_service=session_service,
        session_id="shared-thread",
        tenant_id="tenant-a",
        query="upload",
        uploaded_files=[{"filename": "nda.docx"}],
        uploaded_text=NDA_BODY,
        max_chars=80_000,
    )
    other = prepare_reuse_context(
        enabled=True,
        session_service=session_service,
        session_id="shared-thread",
        tenant_id="tenant-b",
        query="What is confidential under this agreement?",
        uploaded_files=None,
        uploaded_text=None,
        max_chars=80_000,
    )
    assert other["has_session_contract"] is False


def test_isolation_skipped_for_doc_deictic_with_session_contract():
    prior = "What is this contract?"
    follow = "What information is confidential under this agreement?"
    assert (
        should_isolate_turn(follow, prior_user=prior, has_session_contract=False)
        is True
    )
    assert (
        should_isolate_turn(follow, prior_user=prior, has_session_contract=True)
        is False
    )


def test_context_manager_keeps_history_for_session_contract_followup():
    history = [
        {"role": "user", "content": "What is this contract?"},
        {"role": "assistant", "content": "This is an NDA between A and B."},
    ]
    cm = ContextManager()
    summary = cm.process(
        "What information is confidential under this agreement?",
        history,
        has_session_contract=True,
    )
    assert summary.isolate_turn is False
    assert summary.is_follow_up is True
    assert len(summary.recent_messages) > 0


def test_route_clause_qa_to_case1():
    intent = IntentResult(
        primary_intent=UserIntent.LEGAL_RESEARCH,
        secondary_intents=[],
        confidence=0.5,
        reasoning="test",
        requires_upload=False,
        requires_web_retrieval=True,
        agent_required=UserIntent.LEGAL_RESEARCH,
    )
    route = RoutingResult(
        decision=RoutingDecision.CLARIFY_USER,
        agent_name=None,
        web_retrieval_enabled=False,
        guardrails_level="minimal",
        timeout_seconds=10,
        reason="missing upload",
    )
    ctx = {
        "has_session_contract": True,
        "session_contract_text": NDA_BODY,
        "session_id": "s1",
    }
    new_intent, new_route = _apply_contract_reuse_routing(
        "What information is confidential under this agreement?",
        ctx,
        intent,
        route,
    )
    assert new_intent.primary_intent == UserIntent.CONTRACT_REVIEW
    assert new_route.decision == RoutingDecision.CONTRACT_REVIEW_AGENT
    assert new_route.agent_name == "review"


def test_route_whole_doc_summary_stays_on_summary():
    intent = IntentResult(
        primary_intent=UserIntent.LEGAL_RESEARCH,
        secondary_intents=[],
        confidence=0.5,
        reasoning="test",
        requires_upload=False,
        requires_web_retrieval=False,
        agent_required=UserIntent.LEGAL_RESEARCH,
    )
    route = RoutingResult(
        decision=RoutingDecision.RESEARCH_AGENT,
        agent_name="research",
        web_retrieval_enabled=True,
        guardrails_level="standard",
        timeout_seconds=45,
        reason="default",
    )
    ctx = {"has_session_contract": True, "session_contract_text": NDA_BODY}
    new_intent, new_route = _apply_contract_reuse_routing(
        "What is this contract?",
        ctx,
        intent,
        route,
    )
    assert new_intent.primary_intent == UserIntent.DOC_PARSING
    assert new_route.decision == RoutingDecision.DOC_PARSING_AGENT
    assert new_route.agent_name == "summary"


def test_build_agent_request_passes_session_contract_to_case1(session_service: SessionService):
    state = session_service.load_or_create("t1", "demo")
    state.matter.contract_text = NDA_BODY
    intent = IntentResult(
        primary_intent=UserIntent.CONTRACT_REVIEW,
        secondary_intents=[],
        confidence=0.9,
        reasoning="reuse",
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
        reason="case1",
    )
    req = build_agent_request(
        query="What is confidential under this agreement?",
        session_id="t1",
        tenant_id="demo",
        intent_result=intent,
        routing_result=route,
        research_type="normal",
        uploaded_files=None,
        session_contract_text=NDA_BODY,
        session_state=state,
    )
    assert req.contract_text == NDA_BODY
    assert req.context.get("contract_text") == NDA_BODY
    assert req.context.get("content") == NDA_BODY
    assert req.context.get("session", {}).get("thread_id") == "t1"


@pytest.mark.asyncio
async def test_nda_summary_then_confidential_followup_without_reupload(
    session_service: SessionService,
):
    """Integration-style: turn1 persist → turn2 Case 1 with contract_text, no clarify."""
    from legal_ai_platform.orchestration.intent_orchestration import OrchestrationFlow

    summary_agent = MagicMock()
    summary_agent.execute = AsyncMock(
        return_value=SimpleNamespace(
            success=True,
            output="This NDA defines Confidential Information broadly.",
            artifacts=None,
        )
    )
    review_agent = MagicMock()
    review_agent.execute = AsyncMock(
        return_value=SimpleNamespace(
            success=True,
            output="Confidential Information includes customer lists, pricing, and source code.",
            artifacts=None,
        )
    )
    registry = MagicMock()
    registry.get = MagicMock(
        side_effect=lambda name: {"summary": summary_agent, "review": review_agent}.get(
            name
        )
    )

    flow = OrchestrationFlow(
        llm_client=None,
        registry=registry,
        session_service=session_service,
        v1_session_contract_reuse_enabled=True,
        v1_session_contract_max_chars=80_000,
    )
    # Bypass LLM classifier/router — force deterministic intents via monkeypatch.
    async def fake_classify(query, **_kwargs):
        if is_whole_doc_summary_query(query):
            return IntentResult(
                primary_intent=UserIntent.DOC_PARSING,
                secondary_intents=[],
                confidence=0.95,
                reasoning="test",
                requires_upload=True,
                requires_web_retrieval=False,
                agent_required=UserIntent.DOC_PARSING,
            )
        return IntentResult(
            primary_intent=UserIntent.LEGAL_RESEARCH,
            secondary_intents=[],
            confidence=0.6,
            reasoning="test",
            requires_upload=False,
            requires_web_retrieval=True,
            agent_required=UserIntent.LEGAL_RESEARCH,
        )

    async def fake_route(*, intent_result, query, tenant_context, **_kwargs):
        if intent_result.primary_intent == UserIntent.DOC_PARSING:
            if not (
                tenant_context.get("uploaded_file")
                or tenant_context.get("has_session_contract")
            ):
                return RoutingResult(
                    decision=RoutingDecision.CLARIFY_USER,
                    agent_name=None,
                    web_retrieval_enabled=False,
                    guardrails_level="minimal",
                    timeout_seconds=10,
                    reason="Please upload a document.",
                )
            return RoutingResult(
                decision=RoutingDecision.DOC_PARSING_AGENT,
                agent_name="summary",
                web_retrieval_enabled=False,
                guardrails_level="minimal",
                timeout_seconds=30,
                reason="summary",
            )
        return RoutingResult(
            decision=RoutingDecision.CLARIFY_USER,
            agent_name=None,
            web_retrieval_enabled=False,
            guardrails_level="minimal",
            timeout_seconds=10,
            reason="Please upload the contract.",
        )

    flow.intent_classifier.classify = fake_classify  # type: ignore[method-assign]
    flow.routing_engine.route = fake_route  # type: ignore[method-assign]
    flow._resolve_entity = AsyncMock(return_value=None)  # type: ignore[method-assign]

    session_id = "nda-e2e"
    tenant_id = "acme"
    files = [{"filename": "NDA.docx", "text": NDA_BODY, "content": NDA_BODY}]

    turn1 = await flow.process_query(
        query="What is this contract?",
        session_id=session_id,
        tenant_id=tenant_id,
        uploaded_files=files,
        tenant_context={"ui_mode": "research"},
    )
    assert turn1["status"] == "success"
    assert turn1["path"] == "summary"
    summary_agent.execute.assert_awaited()
    req1 = summary_agent.execute.await_args.args[0]
    assert NDA_BODY[:40] in (req1.context.get("content") or "")

    history = [
        {"role": "user", "content": "What is this contract?"},
        {"role": "assistant", "content": turn1["response"]},
    ]
    turn2 = await flow.process_query(
        query="What information is confidential under this agreement?",
        session_id=session_id,
        tenant_id=tenant_id,
        uploaded_files=None,
        conversation_history=history,
        tenant_context={"ui_mode": "research"},
    )
    assert turn2["status"] != "clarification_needed"
    assert turn2["path"] == "review"
    review_agent.execute.assert_awaited()
    req2 = review_agent.execute.await_args.args[0]
    assert req2.contract_text == NDA_BODY
    assert req2.context.get("contract_text") == NDA_BODY
