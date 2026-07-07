"""Tests for research planner and failure mode."""

from __future__ import annotations

from deep_research_from_scratch.failure_mode import build_failure_report, make_failure
from deep_research_from_scratch.research_planner import generate_research_plan
from deep_research_from_scratch.validation.models import ResolvedEntity


def test_research_plan_criminal_case():
    resolved = ResolvedEntity(
        entity="Gurmeet Ram Rahim Singh",
        aliases=["Ram Rahim"],
        entity_type="person",
        landmark_candidates=["2017 rape conviction"],
        expanded_search_terms=["Gurmeet Ram Rahim conviction"],
    )
    plan = generate_research_plan("Research Ram Rahim case", resolved)
    assert plan.steps
    assert plan.topic_type == "criminal_case"
    assert any("landmark" in s.objective.lower() or "proceeding" in s.objective.lower() for s in plan.steps)


def test_failure_report_structure():
    failure = make_failure(
        "NO_ALIGNED_SOURCES",
        "No entity-aligned sources found.",
        searches=["Ram Rahim", "Gurmeet Ram Rahim"],
        required=["Supreme Court judgment on conviction"],
    )
    report = build_failure_report(failure)
    assert "Research Incomplete" in report
    assert "Ram Rahim" in report
    assert "Supreme Court" in report
