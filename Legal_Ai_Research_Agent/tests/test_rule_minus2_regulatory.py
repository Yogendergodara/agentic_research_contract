"""Tests for RULE -2 regulatory exceptions and MODE 2 routing (Fix 2)."""

from unittest.mock import MagicMock, patch

from deep_research_from_scratch.prompts import (
    REGULATORY_QUERY_DETECTION_BLOCK,
    TOA_SOURCE_ISOLATION_BLOCK,
    suggest_directions_prompt,
    transform_messages_into_normal_research_topic_prompt,
)
from deep_research_from_scratch.research_agent_normal import _is_universal_toa_exclusion
from deep_research_from_scratch.research_agent_scope import (
    _is_regulatory_in_scope,
    clarify_with_user,
)
from deep_research_from_scratch.retrieval_mode import infer_retrieval_mode_fallback, resolve_retrieval_mode
from deep_research_from_scratch.source_registry import RetrievedSource


def test_crr_query_is_regulatory_in_scope():
    """2.1 — CRR query must not be treated as out-of-scope trivia."""
    assert _is_regulatory_in_scope("What is the current CRR set by RBI?")


def test_repo_rate_is_regulatory_in_scope():
    """2.2 — Repo rate query is in scope."""
    assert _is_regulatory_in_scope("What is the current repo rate?")


def test_cci_threshold_is_regulatory_in_scope():
    """2.3 — CCI threshold query is in scope."""
    assert _is_regulatory_in_scope("What is the CCI turnover threshold for merger filing?")


def test_biryani_query_not_regulatory_in_scope():
    """2.4 — Pure trivia is not regulatory in scope."""
    assert not _is_regulatory_in_scope("What is the best biryani recipe in Hyderabad?")


@patch("deep_research_from_scratch.research_agent_scope._get_model")
def test_clarify_skips_rule_minus2_for_crr(mock_get_model):
    """2.1 — clarify_with_user bypasses suggest_directions LLM for regulatory queries."""
    from langchain_core.messages import HumanMessage

    state = {"messages": [HumanMessage(content="What is the current CRR set by RBI?")]}
    config = {"configurable": {"research_mode": "normal", "thread_id": "s1"}}

    with patch("deep_research_from_scratch.research_agent_scope.app_config.ALLOW_CLARIFICATION", True):
        with patch("deep_research_from_scratch.research_agent_scope.record_transcript"):
            result = clarify_with_user(state, config)

    assert result.goto == "resolve_entities"
    mock_get_model.assert_not_called()


@patch("deep_research_from_scratch.research_agent_scope._get_model")
def test_clarify_allows_trivia_through_llm(mock_get_model):
    """2.4 — Non-regulatory trivia still goes through suggest_directions LLM."""
    mock_model = MagicMock()
    mock_structured = MagicMock()
    mock_response = MagicMock()
    mock_response.action = "direct_response"
    mock_response.direct_response = "That's outside my area."
    mock_structured.invoke.return_value = mock_response
    mock_model.with_structured_output.return_value = mock_structured
    mock_get_model.return_value = mock_model

    state = {
        "messages": [
            MagicMock(type="human", content="Tell me an IPL joke"),
        ]
    }
    # Patch isinstance checks for HumanMessage
    from langchain_core.messages import HumanMessage

    state = {"messages": [HumanMessage(content="Tell me an IPL joke")]}

    with patch("deep_research_from_scratch.research_agent_scope.app_config.ALLOW_CLARIFICATION", True):
        with patch("deep_research_from_scratch.research_agent_scope.record_transcript"):
            result = clarify_with_user(state, {"configurable": {"research_mode": "normal", "thread_id": "s1"}})

    assert result.goto == "__end__"
    mock_get_model.assert_called_once()


def test_crr_query_resolves_to_mode2():
    """2.5 — CRR query resolves to MODE 2."""
    query = "What is the current CRR set by RBI?"
    mode = infer_retrieval_mode_fallback(query, "")
    assert mode == 2


def test_regulatory_brief_prompt_contains_detection_block():
    """2.5 — Normal brief prompt includes regulatory detection guidance."""
    assert "REGULATORY" in REGULATORY_QUERY_DETECTION_BLOCK
    assert "CRR" in REGULATORY_QUERY_DETECTION_BLOCK
    assert REGULATORY_QUERY_DETECTION_BLOCK in transform_messages_into_normal_research_topic_prompt


def test_rule_minus2_prompt_has_regulatory_exceptions():
    assert "INDIAN REGULATORY AND FINANCIAL LAW" in suggest_directions_prompt
    assert "MIXED LEGAL / NON-LEGAL" in suggest_directions_prompt


def test_toa_isolation_block_in_final_report_prompt():
    from deep_research_from_scratch.prompts import final_report_generation_prompt

    assert TOA_SOURCE_ISOLATION_BLOCK in final_report_generation_prompt


def test_universal_exclusion_us_law():
    src = RetrievedSource(url="https://www.law.cornell.edu/uscode", title="US Code")
    assert _is_universal_toa_exclusion(src)
