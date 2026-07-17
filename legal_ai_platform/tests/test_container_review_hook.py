"""Container registers ReviewRouter on the same 'review' hook."""

from legal_ai_platform.agents.review.adhoc_test_agent import AdhocTestAgent
from legal_ai_platform.review_orch import ReviewRouter
from legal_ai_platform.config import PlatformSettings
from legal_ai_platform.container import PlatformContainer, reset_container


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
