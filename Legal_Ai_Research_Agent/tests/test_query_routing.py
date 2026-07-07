"""Tests for query-type routing."""

from deep_research_from_scratch.query_routing import (
    QueryClass,
    classify_query_class,
    parse_statute_reference,
)
from deep_research_from_scratch.research_classification import ResearchType
from deep_research_from_scratch.validation.models import ResolvedEntity


def test_parse_statute_reference_bns():
    ref = parse_statute_reference("What is Section 438 of BNS?")
    assert ref is not None
    assert ref["section"] == "438"
    assert ref["statute"] == "bns"


def test_classify_statute_lookup(monkeypatch):
    monkeypatch.setattr(
        "deep_research_from_scratch.query_routing.app_config.ENABLE_QUERY_ROUTING",
        True,
    )
    monkeypatch.setattr(
        "deep_research_from_scratch.query_routing.app_config.ENABLE_STATUTE_FAST_PATH",
        True,
    )
    decision = classify_query_class(
        user_query="What is Section 438 of BNS?",
        brief="",
        research_type=ResearchType.STATUTORY_INTERPRETATION,
    )
    assert decision.query_class == QueryClass.STATUTE_LOOKUP
    assert decision.model_role == "fast"
    assert decision.latency_budget == "1-3s"
    assert decision.is_statute_fastpath is True


def test_classify_definition_query(monkeypatch):
    monkeypatch.setattr(
        "deep_research_from_scratch.query_routing.app_config.ENABLE_QUERY_ROUTING",
        True,
    )
    decision = classify_query_class(
        user_query="What is anticipatory bail?",
        brief="",
        research_type=ResearchType.EXPLANATION,
    )
    assert decision.query_class == QueryClass.DEFINITION
    assert decision.model_role == "fast"


def test_classify_single_case(monkeypatch):
    monkeypatch.setattr(
        "deep_research_from_scratch.query_routing.app_config.ENABLE_QUERY_ROUTING",
        True,
    )
    resolved = ResolvedEntity(
        entity="Jitendra Nath Singh v. Supreme Court",
        entity_type="case",
        confidence=90.0,
    )
    decision = classify_query_class(
        user_query="Summarize Jitendra Nath Singh case",
        brief="",
        resolved_entity=resolved,
    )
    assert decision.query_class == QueryClass.SINGLE_CASE
    assert decision.model_role == "writer"


def test_classify_comparative(monkeypatch):
    monkeypatch.setattr(
        "deep_research_from_scratch.query_routing.app_config.ENABLE_QUERY_ROUTING",
        True,
    )
    decision = classify_query_class(
        user_query="Compare IPC 498A with BNS provisions",
        brief="",
        research_type=ResearchType.COMPARATIVE_ANALYSIS,
    )
    assert decision.query_class == QueryClass.COMPARATIVE
    assert decision.latency_budget == "3-10s"


def test_routing_disabled_returns_defaults(monkeypatch):
    monkeypatch.setattr(
        "deep_research_from_scratch.query_routing.app_config.ENABLE_QUERY_ROUTING",
        False,
    )
    decision = classify_query_class(user_query="Section 302 IPC")
    assert decision.query_class == QueryClass.COMPLEX
    assert decision.model_role == "writer"
    assert decision.is_statute_fastpath is False


def test_analytical_section_query_skips_statute_fastpath(monkeypatch):
    """Grounds/challenge queries citing a section need full research, not statute-only."""
    monkeypatch.setattr(
        "deep_research_from_scratch.query_routing.app_config.ENABLE_QUERY_ROUTING",
        True,
    )
    monkeypatch.setattr(
        "deep_research_from_scratch.query_routing.app_config.ENABLE_STATUTE_FAST_PATH",
        True,
    )
    decision = classify_query_class(
        user_query=(
            "What grounds are available to challenge an arbitral award "
            "under Section 34 of the Arbitration Act?"
        ),
        brief="",
    )
    assert decision.query_class == QueryClass.COMPLEX
    assert decision.is_statute_fastpath is False
    assert decision.model_role == "reasoning"
    assert decision.details.get("section") == "34"


def test_pure_section_lookup_still_uses_fastpath(monkeypatch):
    monkeypatch.setattr(
        "deep_research_from_scratch.query_routing.app_config.ENABLE_QUERY_ROUTING",
        True,
    )
    monkeypatch.setattr(
        "deep_research_from_scratch.query_routing.app_config.ENABLE_STATUTE_FAST_PATH",
        True,
    )
    decision = classify_query_class(
        user_query="What is Section 438 of BNS?",
        brief="",
    )
    assert decision.query_class == QueryClass.STATUTE_LOOKUP
    assert decision.is_statute_fastpath is True
