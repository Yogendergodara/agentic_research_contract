"""Tests for generic research-type classification and adaptive planning."""

from __future__ import annotations

import pytest

from deep_research_from_scratch.research_classification import (
    ResearchType,
    classify_research_type,
    coerce_research_type,
    expand_queries_for_type,
    get_research_type_plan,
    get_retrieval_strategy,
    required_coverage_dimensions,
    synthesis_guidance,
)


# ── Phase 1: classification ──────────────────────────────────────────────────

@pytest.mark.parametrize(
    "query,expected",
    [
        ("Compare GDPR and DPDP.", ResearchType.COMPARATIVE_ANALYSIS),
        (
            "Identify key legal risks in acquiring a company that processes "
            "large volumes of personal data.",
            ResearchType.DUE_DILIGENCE,
        ),
        ("Should our company adopt a multi-model AI architecture?", ResearchType.DECISION_SUPPORT),
        ("What caused the 2008 financial crisis?", ResearchType.HISTORICAL_ANALYSIS),
        (
            "Research Supreme Court and High Court judgments on anticipatory "
            "bail in cyber fraud cases.",
            ResearchType.CASE_LAW_RESEARCH,
        ),
        ("What is anticipatory bail?", ResearchType.FACT_LOOKUP),
        ("Explain how the doctrine of basic structure works.", ResearchType.EXPLANATION),
        ("Why did the production server crash last night?", ResearchType.ROOT_CAUSE_ANALYSIS),
        ("What are the latest trends in data privacy enforcement?", ResearchType.TREND_ANALYSIS),
        ("Evaluate the pros and cons of arbitration clauses.", ResearchType.EVALUATION_CRITIQUE),
    ],
)
def test_classify_research_type(query: str, expected: ResearchType):
    research_type, confidence = classify_research_type(query, query)
    assert research_type == expected
    assert 40.0 <= confidence <= 99.0


def test_empty_query_defaults_to_open_exploration():
    research_type, confidence = classify_research_type("", "")
    assert research_type == ResearchType.OPEN_EXPLORATION
    assert confidence > 0


def test_no_signal_short_query_is_fact_lookup():
    rt, _ = classify_research_type("blue carbon credits India", "blue carbon credits India")
    assert rt in (ResearchType.FACT_LOOKUP, ResearchType.OPEN_EXPLORATION)


# ── Phase 2: adaptive plans ──────────────────────────────────────────────────

def test_every_type_has_a_plan():
    for rt in ResearchType:
        plan = get_research_type_plan(rt)
        assert plan, f"{rt} has no plan"
        for objective, targets in plan:
            assert objective
            assert isinstance(targets, list)


def test_comparative_plan_has_expected_steps():
    objectives = [step[0].lower() for step in get_research_type_plan(ResearchType.COMPARATIVE_ANALYSIS)]
    joined = " ".join(objectives)
    assert "comparison dimensions" in joined
    assert "similarities" in joined
    assert "differences" in joined


# ── Phase 3: retrieval strategy ──────────────────────────────────────────────

def test_fact_lookup_uses_single_best_source():
    strategy = get_retrieval_strategy(ResearchType.FACT_LOOKUP)
    assert strategy.single_best is True
    assert strategy.breadth == 1


def test_investigation_seeks_opposing_and_multi_source():
    strategy = get_retrieval_strategy(ResearchType.RESEARCH_INVESTIGATION)
    assert strategy.multi_source is True
    assert strategy.seek_opposing is True


def test_query_expansion_uses_type_augmentations():
    queries = expand_queries_for_type("GDPR vs DPDP", ResearchType.COMPARATIVE_ANALYSIS, limit=3)
    assert queries
    assert len(queries) <= 3
    assert all(q.startswith("GDPR vs DPDP") for q in queries)
    assert any("differences" in q or "similarities" in q for q in queries)


def test_query_expansion_empty_base_returns_empty():
    assert expand_queries_for_type("", ResearchType.RISK_ASSESSMENT) == []


# ── Phase 4: coverage requirements ───────────────────────────────────────────

def test_comparative_required_dimensions():
    dims = [d.lower() for d in required_coverage_dimensions(ResearchType.COMPARATIVE_ANALYSIS)]
    for needed in ("similarities", "differences", "tradeoffs", "conclusion"):
        assert needed in dims


def test_risk_required_dimensions():
    dims = [d.lower() for d in required_coverage_dimensions(ResearchType.RISK_ASSESSMENT)]
    for needed in ("risks", "impact", "likelihood", "mitigation"):
        assert needed in dims


def test_required_dimensions_are_unique():
    for rt in ResearchType:
        dims = required_coverage_dimensions(rt)
        assert len(dims) == len({d.lower() for d in dims})


# ── Phase 7: synthesis guidance + helpers ────────────────────────────────────

def test_synthesis_guidance_present_for_all_types():
    for rt in ResearchType:
        assert synthesis_guidance(rt).strip()


def test_coerce_research_type_roundtrip():
    assert coerce_research_type("Comparative Analysis") == ResearchType.COMPARATIVE_ANALYSIS
    assert coerce_research_type(ResearchType.RISK_ASSESSMENT) == ResearchType.RISK_ASSESSMENT
    assert coerce_research_type("nonsense") == ResearchType.OPEN_EXPLORATION
