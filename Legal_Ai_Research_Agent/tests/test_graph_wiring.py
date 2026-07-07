"""Tests to verify LangGraph workflow architectures, node registrations, and transitions."""

from deep_research_from_scratch.multi_agent_supervisor import get_supervisor_graph
from deep_research_from_scratch.research_agent import researcher_agent
from deep_research_from_scratch.research_agent_full import deep_researcher_builder
from deep_research_from_scratch.research_agent_normal import normal_researcher_builder
from deep_research_from_scratch.research_agent_scope import get_scope_graph

agent = deep_researcher_builder.compile()
normal_agent = normal_researcher_builder.compile()


def test_full_agent_graph_wiring():
    """Verify nodes in the full multi-agent research graph are registered correctly."""
    nodes = agent.get_graph().nodes
    node_names = set(nodes.keys())

    # Assert all core nodes are present
    assert "load_memory" in node_names
    assert "compact_conversation" in node_names
    assert "reset_turn_context" in node_names
    assert "clarify_with_user" in node_names
    assert "write_research_brief" in node_names
    assert "bootstrap_research" in node_names
    assert "supervisor_subgraph" in node_names
    assert "enrich_sources" in node_names
    assert "validate_and_score_sources" in node_names
    assert "extract_evidence" in node_names
    assert "final_report_generation" in node_names
    assert "verify_report" in node_names
    assert "sanitize_report" in node_names
    assert "finalize_report" in node_names

    # write_research_brief must branch on RETRIEVAL_MODE (MODE 1 → writer directly)
    graph = agent.get_graph()
    write_edges = [
        e for e in graph.edges if getattr(e, "source", None) == "write_research_brief"
    ]
    write_targets = {getattr(e, "target", None) for e in write_edges}
    assert "final_report_generation" in write_targets
    assert "enrich_research_brief_context" in write_targets


def test_scope_graph_wiring():
    """Verify nodes in the scoping graph are registered correctly."""
    nodes = get_scope_graph().get_graph().nodes
    node_names = set(nodes.keys())

    assert "load_memory" in node_names
    assert "compact_conversation" in node_names
    assert "reset_turn_context" in node_names
    assert "clarify_with_user" in node_names
    assert "write_research_brief" in node_names


def test_normal_agent_graph_wiring():
    """Verify the normal research graph includes the clarification gate."""
    nodes = normal_agent.get_graph().nodes
    node_names = set(nodes.keys())

    assert "load_memory" in node_names
    assert "compact_conversation" in node_names
    assert "reset_turn_context" in node_names
    assert "clarify_with_user" in node_names
    assert "write_research_brief" in node_names
    assert "normal_researcher" in node_names
    assert "generate_normal_answer" in node_names


def test_researcher_agent_graph_wiring():
    """Verify nodes in the standard research agent graph are registered correctly, including compaction."""
    nodes = researcher_agent.get_graph().nodes
    node_names = set(nodes.keys())

    assert "compact_research_context" in node_names
    assert "llm_call" in node_names
    assert "tool_node" in node_names
    assert "compress_research" in node_names


def test_supervisor_agent_graph_wiring():
    """Verify nodes in the multi-agent supervisor graph are registered correctly, including compaction."""
    nodes = get_supervisor_graph().get_graph().nodes
    node_names = set(nodes.keys())

    assert "compact_supervisor_context" in node_names
    assert "supervisor" in node_names
    assert "supervisor_tools" in node_names
