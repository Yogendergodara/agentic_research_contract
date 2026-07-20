"""Container registers ReviewRouter on the same 'review' hook."""

from legal_ai_platform.agents.review.adhoc_test_agent import AdhocTestAgent
from legal_ai_platform.review_orch import ReviewRouter
from legal_ai_platform.config import PlatformSettings
from legal_ai_platform.container import PlatformContainer, reset_container
from legal_ai_platform.intent_classification.enums import RoutingDecision
from legal_ai_platform.intent_classification.routing_engine import ROUTING_TO_TASK_TYPE


def test_container_registers_review_router_on_review_key(tmp_path):
    reset_container()
    settings = PlatformSettings(
        platform_session_dir=str(tmp_path / "sessions"),
        review_intent_llm_enabled=False,
        platform_owns_long_term_memory=False,
    )
    container = PlatformContainer(settings=settings)
    try:
        agent = container.registry.get("review")
        assert agent is not None
        assert isinstance(agent, ReviewRouter)
        assert agent.agent_type == "review"
        case4 = agent._case_agents.get("adhoc_test")
        assert case4 is not None
        assert isinstance(case4, AdhocTestAgent)
        assert "research" in container.registry.list_task_types()
        assert "review" in container.registry.list_task_types()
    finally:
        reset_container()


def test_intent_routing_agent_names_resolve_to_registered_agents(tmp_path):
    """Every v1 routing decision this task touches must resolve to a real agent.

    RESEARCH_AGENT/CONTRACT_REVIEW_AGENT/DOC_PARSING_AGENT are the research,
    review, and summary lanes exercised by the chat UI. CASE_PREPARATION_AGENT
    ("litigation") and DRAFTING_AGENT ("drafting") have the same unregistered-key
    gap but are a known, separate, pre-existing issue — out of scope here.
    """
    reset_container()
    settings = PlatformSettings(
        platform_session_dir=str(tmp_path / "sessions"),
        review_intent_llm_enabled=False,
        platform_owns_long_term_memory=False,
    )
    container = PlatformContainer(settings=settings)
    try:
        registered = set(container.registry.list_task_types())
        for decision in (
            RoutingDecision.RESEARCH_AGENT,
            RoutingDecision.CONTRACT_REVIEW_AGENT,
            RoutingDecision.DOC_PARSING_AGENT,
        ):
            agent_name = ROUTING_TO_TASK_TYPE[decision]
            assert agent_name in registered, (
                f"{decision} maps to task_type '{agent_name}', "
                f"which is not registered ({registered})"
            )
    finally:
        reset_container()
