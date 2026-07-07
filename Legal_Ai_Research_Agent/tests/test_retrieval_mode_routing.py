"""Regression tests for RETRIEVAL_MODE classification and routing."""

from __future__ import annotations

import time
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from deep_research_from_scratch.research_agent_full import route_after_deep_brief
from deep_research_from_scratch.research_agent_normal import (
    _route_after_brief,
    generate_normal_answer,
    normal_researcher,
)
from deep_research_from_scratch.retrieval_mode import (
    infer_retrieval_mode_fallback,
    parse_retrieval_mode,
    resolve_retrieval_mode,
)
from deep_research_from_scratch.source_registry import RetrievedSource
from deep_research_from_scratch.state_scope import AgentState

_TEMPLATE_MARKERS = (
    "Topic Snapshot",
    "Key Authorities",
    "Key Points",
    "Table of Authorities",
    "Jurisdiction:",
    "Date sensitivity:",
)


def _assert_no_template(content: str) -> None:
    lower = content.lower()
    for marker in _TEMPLATE_MARKERS:
        assert marker.lower() not in lower, f"Unexpected template marker: {marker}"


# ── Unit: mode parsing / inference ───────────────────────────────────────────


@pytest.mark.parametrize(
    "brief,expected",
    [
        ("RETRIEVAL_MODE: 1\nUser wants definition of contract.", 1),
        ("RETRIEVAL_MODE: 2\nFetch Section 34(2A) text.", 2),
        ("retrieval_mode: 3\nFull M&A risk memo.", 3),
        ("No mode line here.", None),
    ],
)
def test_parse_retrieval_mode(brief, expected):
    assert parse_retrieval_mode(brief) == expected


@pytest.mark.parametrize(
    "query,expected",
    [
        ("What is a contract?", 1),
        ("Tell me about Section 306 IPC", 1),
        ("What is mens rea?", 1),
        ("where is supreme court of india located", 1),
        ("What does Section 34(2A) of the Arbitration Act say exactly?", 2),
        ("Is DPDP Act in force right now?", 2),
        ("What is the current status of the Byju's insolvency case?", 2),
        (
            "Identify all legal risks in acquiring a healthcare technology company that processes patient data",
            3,
        ),
        (
            "Analyze Supreme Court jurisprudence on lifting the corporate veil",
            3,
        ),
    ],
)
def test_infer_retrieval_mode_fallback(query, expected):
    assert infer_retrieval_mode_fallback(query) == expected


def test_resolve_prefers_brief_over_fallback():
    brief = "RETRIEVAL_MODE: 2\nBrief about a provision."
    assert resolve_retrieval_mode(brief, "What is a contract?") == 2


def test_route_after_brief_mode1_skips_search():
    state = AgentState(
        messages=[HumanMessage(content="What is a contract?")],
        research_brief="RETRIEVAL_MODE: 1\nDefine contract under Indian law.",
        retrieval_mode=1,
    )
    assert _route_after_brief(state) == "generate_normal_answer"


def test_route_after_brief_mode3_runs_search():
    state = AgentState(
        messages=[HumanMessage(content="Analyze veil piercing precedents")],
        research_brief="RETRIEVAL_MODE: 3\nFull SC research on veil piercing.",
        retrieval_mode=3,
    )
    assert _route_after_brief(state) == "normal_researcher"


def test_route_after_deep_brief_mode1_skips_pipeline():
    state = AgentState(
        messages=[HumanMessage(content="What is mens rea?")],
        research_brief="RETRIEVAL_MODE: 1\nExplain mens rea.",
        retrieval_mode=1,
    )
    assert route_after_deep_brief(state) == "final_report_generation"


def test_route_after_deep_brief_mode3_continues():
    state = AgentState(
        messages=[HumanMessage(content="M&A risk memo")],
        research_brief="RETRIEVAL_MODE: 3\nHealthcare M&A risks.",
        retrieval_mode=3,
    )
    assert route_after_deep_brief(state) == "enrich_research_brief_context"


# ── Integration: MODE 1 — no search ───────────────────────────────────────────


@pytest.mark.asyncio
async def test_mode1_generate_normal_answer_no_search():
    """Test 1/3/9 — simple definition: no retrieval, no template."""
    state = AgentState(
        messages=[HumanMessage(content="What is a contract?")],
        research_brief="RETRIEVAL_MODE: 1\nUser wants definition of contract.",
        retrieval_mode=1,
        notes=[],
        retrieved_sources=[],
    )
    mock_response = MagicMock()
    mock_response.content = (
        "A contract under Indian law is a legally binding agreement between parties, "
        "enforceable under the Indian Contract Act, 1872 when offer, acceptance, "
        "consideration, capacity, and lawful object are present.\n\n"
        "This is AI-assisted legal research — consult a qualified Indian lawyer "
        "for advice specific to your situation."
    )

    with patch(
        "deep_research_from_scratch.research_agent_normal.ainvoke_with_retry",
        new=AsyncMock(return_value=mock_response),
    ) as mock_llm:
        with patch(
            "deep_research_from_scratch.research_agent_normal.get_retrieval_client"
        ) as mock_client_factory:
            result = await generate_normal_answer(state, config={"configurable": {"thread_id": "t1"}})

    mock_client_factory.assert_not_called()
    mock_llm.assert_called_once()
    content = result["final_report"]
    _assert_no_template(content)
    assert len(content.split()) < 300


@pytest.mark.asyncio
async def test_mode1_section_306_no_template():
    """Test 2 — section description without template."""
    state = AgentState(
        messages=[HumanMessage(content="Tell me about Section 306 IPC")],
        research_brief="RETRIEVAL_MODE: 1\nGeneral description of IPC Section 306.",
        retrieval_mode=1,
        notes=[],
    )
    mock_response = MagicMock()
    mock_response.content = (
        "Section 306 IPC criminalises abetment of suicide. It requires proof that the "
        "accused instigated or aided the suicide. From 1 July 2024, BNS Section 108 "
        "replaces IPC Section 306 for new offences.\n\n"
        "This is AI-assisted legal research — consult a qualified Indian lawyer "
        "for advice specific to your situation."
    )

    with patch(
        "deep_research_from_scratch.research_agent_normal.ainvoke_with_retry",
        new=AsyncMock(return_value=mock_response),
    ):
        result = await generate_normal_answer(state, config={"configurable": {"thread_id": "t2"}})

    _assert_no_template(result["final_report"])
    assert "306" in result["final_report"] or "108" in result["final_report"]


# ── Integration: MODE 2 — capped search ─────────────────────────────────────


@pytest.mark.asyncio
async def test_mode2_caps_search_calls():
    """Test 4/5/7 — targeted retrieval uses at most 2 searches."""
    state = AgentState(
        messages=[HumanMessage(content="What does Section 34(2A) say exactly?")],
        research_brief="RETRIEVAL_MODE: 2\nFetch Arbitration Act Section 34(2A) text.",
        retrieval_mode=2,
        planned_search_queries=[],
    )
    mock_client = MagicMock()
    mock_client.search = AsyncMock(return_value=[])
    mock_client.fetch = AsyncMock(return_value={})

    planner_response = MagicMock()
    planner_response.content = (
        'site:indiacode.nic.in "Arbitration Act" section 34(2A)\n'
        "site:indiankanoon.org Section 34(2A) arbitration supreme court"
    )

    with patch(
        "deep_research_from_scratch.research_agent_normal.get_retrieval_client",
        return_value=mock_client,
    ):
        with patch(
            "deep_research_from_scratch.research_agent_normal.ainvoke_with_retry",
            new=AsyncMock(return_value=planner_response),
        ):
            await normal_researcher(state, config={"configurable": {"thread_id": "t3"}})

    assert mock_client.search.call_count <= 2


# ── Integration: MODE 3 — full search ─────────────────────────────────────────


@pytest.mark.asyncio
async def test_mode3_runs_full_search_budget():
    """Test 6 — complex query runs full search query budget."""
    state = AgentState(
        messages=[
            HumanMessage(
                content="Identify all legal risks in acquiring a healthcare technology company"
            )
        ],
        research_brief="RETRIEVAL_MODE: 3\nHealthcare M&A legal risks.",
        retrieval_mode=3,
        planned_search_queries=[],
    )
    mock_client = MagicMock()
    mock_client.search = AsyncMock(return_value=[])
    mock_client.fetch = AsyncMock(return_value={})

    planner_response = MagicMock()
    planner_response.content = "\n".join(
        f"query angle {i}" for i in range(4)
    )

    with patch(
        "deep_research_from_scratch.research_agent_normal.get_retrieval_client",
        return_value=mock_client,
    ):
        with patch(
            "deep_research_from_scratch.research_agent_normal.ainvoke_with_retry",
            new=AsyncMock(return_value=planner_response),
        ):
            await normal_researcher(state, config={"configurable": {"thread_id": "t4"}})

    assert mock_client.search.call_count >= 1


# ── Test 8: follow-up definitional in session ────────────────────────────────


def test_follow_up_definitional_infers_mode1():
    query = "What does 'data fiduciary' mean?"
    brief = (
        "RETRIEVAL_MODE: 1\n"
        "Following DPDP obligations discussion, user asks what data fiduciary means."
    )
    assert resolve_retrieval_mode(brief, query) == 1


# ── Test 11: MODE 1 latency ───────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_mode1_latency_under_threshold():
    state = AgentState(
        messages=[HumanMessage(content="What is a contract?")],
        research_brief="RETRIEVAL_MODE: 1\nDefine contract.",
        retrieval_mode=1,
    )
    mock_response = MagicMock()
    mock_response.content = "Short contract definition. Disclaimer follows."

    with patch(
        "deep_research_from_scratch.research_agent_normal.ainvoke_with_retry",
        new=AsyncMock(return_value=mock_response),
    ):
        start = time.perf_counter()
        await generate_normal_answer(state, config={"configurable": {"thread_id": "t5"}})
        elapsed = time.perf_counter() - start

    assert elapsed < 5.0


# ── Test 12: format isolation between modes ───────────────────────────────────


@pytest.mark.asyncio
async def test_format_isolation_mode1_then_mode3():
    mode1_state = AgentState(
        messages=[HumanMessage(content="What is a contract?")],
        research_brief="RETRIEVAL_MODE: 1\nDefine contract.",
        retrieval_mode=1,
    )
    primary = RetrievedSource(
        url="https://indiankanoon.org/doc/1/",
        title="Test Case",
        citation="2020 SC 1",
        excerpt="holding text",
        fetched=True,
        authority_tier="primary",
    )
    mode3_state = AgentState(
        messages=[HumanMessage(content="Healthcare M&A risks")],
        research_brief="RETRIEVAL_MODE: 3\nFull risk memo.",
        retrieval_mode=3,
        notes=["[Search: x]\nSome findings"],
        retrieved_sources=[primary],
    )

    r1 = MagicMock()
    r1.content = "Plain prose contract answer. Lawyer disclaimer."
    r3_parts = [
        "# Healthcare M&A Risks\n\n## Direct Answer\n\n**[ESTABLISHED]** Risk analysis "
        "with [Indian Kanoon:1] citation spanning multiple paragraphs of structured memo "
        "content about data protection, regulatory compliance, and clinical trial "
        "obligations under Indian law for healthcare technology acquisitions."
    ]

    async def fake_stream(*_args, **_kwargs):
        for part in r3_parts:
            chunk = MagicMock()
            chunk.content = part
            yield chunk

    with patch(
        "deep_research_from_scratch.research_agent_normal.ainvoke_with_retry",
        new=AsyncMock(return_value=r1),
    ):
        out1 = await generate_normal_answer(mode1_state, config={"configurable": {"thread_id": "t6"}})

    _assert_no_template(out1["final_report"])

    with patch(
        "deep_research_from_scratch.research_agent_normal.astream_with_retry",
        new=fake_stream,
    ), patch(
        "deep_research_from_scratch.research_agent_normal.run_pre_write_validation",
        return_value={"retrieved_sources": [primary], "source_validations": []},
    ), patch(
        "deep_research_from_scratch.research_agent_normal.run_post_write_validation",
        return_value=([], None, None),
    ), patch(
        "deep_research_from_scratch.research_agent_normal._normal_deterministic_checks",
        return_value={"passed": True},
    ):
        out3 = await generate_normal_answer(
            mode3_state, config={"configurable": {"thread_id": "t7"}}
        )

    assert "Direct Answer" in out3["final_report"] or "direct answer" in out3["final_report"].lower()
