"""Tests for normal-mode search query planning."""

from deep_research_from_scratch.research_agent_normal import _build_normal_search_queries
from deep_research_from_scratch.validation.models import ResolvedEntity


def test_build_normal_search_queries_prioritises_entity_terms():
    state = {
        "messages": [],
        "planned_search_queries": [
            "Pune Porsche crash juvenile",
            "Kalyani Nagar accident 2024",
        ],
        "resolved_entity": ResolvedEntity(
            entity="Pune Porsche crash case (minor)",
            entity_type="case",
            expanded_search_terms=[
                "Pune Porsche crash juvenile",
                "Kalyani Nagar accident 2024",
            ],
            resolution_method="knowledge_base",
        ),
    }
    queries = _build_normal_search_queries(
        state,
        llm_queries=['site:indiacode.nic.in "BNS" section 281'],
        brief="Juvenile proceedings in the Pune Porsche crash.",
        max_queries=6,
    )
    assert any("Pune Porsche crash juvenile" in q for q in queries)
    assert any("site:indiankanoon.org" in q and "Pune" in q for q in queries)
    assert queries[0] != 'site:indiacode.nic.in "BNS" section 281'
