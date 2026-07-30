"""Parameterized canaries — topic isolation must work for arbitrary new pairs."""

from __future__ import annotations

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from research_agent.brief_isolation import append_topic_isolation_to_brief
from research_agent.memory_tools import compact_conversation
from research_agent.topic_validation import (
    enforce_new_topic_brief,
    is_strong_follow_up,
    should_isolate_turn,
    topics_are_disjoint,
    validate_topic_alignment,
)

# Eval-confirmed unrelated topic pairs (prior → current)
_DISJOINT_PAIRS = [
    (
        "Is software patentable in India under the Patents Act?",
        "Explain Section 185 of the Companies Act on loans to directors.",
    ),
    (
        "My employer is withholding my annual bonus and salary arrears.",
        "What is the Payment and Settlement Systems Act about?",
    ),
    (
        "Can witness testimony be recorded by video conferencing?",
        "What is patent illegality under Arbitration Act Section 34(2A)?",
    ),
    (
        "What is the Delhi High Court court fee for a ₹5 crore commercial suit?",
        "What are the limits on adjournments in civil trials?",
    ),
    (
        "Draft due diligence for a healthcare SaaS acquisition.",
        "What is anticipatory bail under BNSS?",
    ),
    (
        "Explain promissory estoppel in Indian contract law.",
        "How do I implead a necessary party under the CPC?",
    ),
    (
        "What are DPDP Act consent requirements?",
        "Can Indian parties choose a foreign arbitration seat?",
    ),
    (
        "Force majeure and COVID lockdown treatment in India.",
        "What is liquidated damages under Section 74?",
    ),
    (
        "Maternity leave dismissal under Maternity Benefit Act.",
        "ESOP taxation on exercise for advisors.",
    ),
    (
        "NCLT investigation under Companies Act Section 213.",
        "Landlord refuses to return my security deposit.",
    ),
]


class TestShouldIsolateArbitraryPairs:
    @pytest.mark.parametrize("prior,current", _DISJOINT_PAIRS)
    def test_should_isolate_disjoint_pairs(self, prior: str, current: str):
        assert topics_are_disjoint(current, prior) or should_isolate_turn(
            current, prior_user=prior
        )
        assert should_isolate_turn(current, prior_user=prior)

    def test_strong_follow_up_keeps_context(self):
        assert is_strong_follow_up("tell me more")
        assert is_strong_follow_up("yes please")
        assert is_strong_follow_up("1")
        assert is_strong_follow_up("option 2")
        assert is_strong_follow_up("do research no next question")
        assert not is_strong_follow_up(
            "What about Section 185 of the Companies Act on director loans?"
        )
        assert not should_isolate_turn(
            "1",
            prior_user="What is the interplay of Section 27 and Section 23?",
        )

    def test_what_about_with_new_subject_isolates(self):
        prior = "What is punishment for theft under BNS?"
        current = "What about murder under BNS Section 103?"
        assert should_isolate_turn(current, prior_user=prior)


class TestTopicAlignment:
    def test_aligned_response_passes(self):
        query = "Explain Section 185 of the Companies Act on loans to directors"
        response = (
            "Section 185 of the Companies Act 2013 restricts loans to directors "
            "with limited exceptions after the 2017 amendments."
        )
        assert validate_topic_alignment(query, response)

    def test_hijacked_response_fails(self):
        query = "Explain Section 185 of the Companies Act on loans to directors"
        response = (
            "Patent illegality under Section 34(2A) of the Arbitration Act "
            "allows setting aside domestic arbitral awards."
        )
        assert not validate_topic_alignment(query, response)


class TestBriefIsolationForNewPairs:
    @pytest.mark.parametrize("prior,current", _DISJOINT_PAIRS[:5])
    def test_enforce_new_topic_brief(self, prior: str, current: str):
        brief = (
            "RETRIEVAL_MODE: 2\nTURN_TYPE: FOLLOW_UP\n"
            f"Following discussion of {prior}, user asks about something."
        )
        result = enforce_new_topic_brief(brief, current)
        assert "TURN_TYPE: FOLLOW_UP" not in result.upper()
        assert "TOPIC_LOCK:" in result.upper()
        assert "PRIOR_CONTEXT: none" in result

    def test_append_isolation_without_prior_topics(self):
        messages = [
            HumanMessage(content="What is anticipatory bail?"),
            AIMessage(content="Anticipatory bail is relief under BNSS Section 482."),
        ]
        brief = "RETRIEVAL_MODE: 1\nExplain promissory estoppel."
        result = append_topic_isolation_to_brief(
            brief,
            messages,
            isolate_turn=True,
            query="Explain promissory estoppel.",
        )
        assert "PRIOR_CONTEXT: none" in result
        assert "anticipatory bail" not in result.lower()


class TestCompactConversationIsolation:
    def test_compact_noop_when_isolate_turn(self):
        state = {
            "isolate_turn": True,
            "messages": [
                HumanMessage(content="Q1 about arbitration"),
                AIMessage(content="A1 long " * 200),
                HumanMessage(content="Q2 about maternity leave"),
            ],
        }
        assert compact_conversation(state, config={"configurable": {"thread_id": "t1"}}) == {}
