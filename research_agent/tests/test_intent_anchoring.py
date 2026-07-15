"""Track A/B regression: intent anchoring and session state isolation."""

from __future__ import annotations

from langchain_core.messages import AIMessage, HumanMessage

from deep_research_from_scratch.brief_isolation import append_topic_isolation_to_brief
from deep_research_from_scratch.citation_guard import guard_citation_scope
from deep_research_from_scratch.topic_validation import (
    enforce_new_topic_brief,
    extract_topic_lock,
    is_self_contained_new_topic,
    is_topic_change_signal,
    named_code_engaged,
    response_has_fabricated_institutions,
    response_has_wrong_topic_markers,
    strip_fabricated_institutions,
    validate_response_matches_query,
)


class TestTopicLockExtraction:
    def test_companies_act_185(self):
        q = "Explain Section 185 of the Companies Act on loans to directors"
        lock = extract_topic_lock(q).lower()
        assert "185" in lock
        assert "companies" in lock
        assert is_self_contained_new_topic(q)

    def test_landlord_deposit(self):
        q = "My landlord won't return my security deposit."
        assert is_self_contained_new_topic(q)
        lock = extract_topic_lock(q).lower()
        assert "landlord" in lock or "deposit" in lock or "security" in lock

    def test_bns_named(self):
        q = "What is the punishment for culpable homicide not amounting to murder under BNS?"
        assert is_self_contained_new_topic(q)
        assert "bns" in extract_topic_lock(q).lower()


class TestTopicChangeSignal:
    def test_namaste_different_matter(self):
        assert is_topic_change_signal(
            "namaste, I need help with a different legal matter"
        )

    def test_something_else(self):
        assert is_topic_change_signal("let's talk about something else")


class TestWrongTopicMarkers:
    def test_section_185_rejects_arbitration(self):
        q = "Explain Section 185 of the Companies Act on loans to directors"
        bad = (
            "Under Section 34(2A) of the Arbitration Act, patent illegality "
            "allows setting aside domestic awards."
        )
        assert response_has_wrong_topic_markers(q, bad)
        assert not validate_response_matches_query(q, bad)

    def test_section_185_accepts_loans(self):
        q = "Explain Section 185 of the Companies Act on loans to directors"
        good = (
            "Section 185 of the Companies Act, 2013 restricts loans to directors "
            "except in specified cases."
        )
        assert validate_response_matches_query(q, good)

    def test_landlord_rejects_patent_illegality(self):
        q = "My landlord won't return my security deposit."
        bad = "Patent illegality under Section 34(2A) was discussed by the Kadapa Committee."
        assert response_has_wrong_topic_markers(q, bad)
        assert response_has_fabricated_institutions(bad)
        assert not validate_response_matches_query(q, bad)


class TestNamedCodeEnforcement:
    def test_bns_must_appear(self):
        q = "What is the punishment for culpable homicide not amounting to murder under BNS?"
        assert not named_code_engaged(q, "The punishment is under Section 304 IPC.")
        assert named_code_engaged(
            q,
            "Under BNS this is addressed (historically IPC Section 304).",
        )


class TestIsolateTurnBrief:
    def test_isolate_turn_skips_prior_topic_injection(self):
        messages = [
            HumanMessage(content="What is patent illegality?"),
            AIMessage(content="Patent illegality is a ground under Section 34(2A)."),
            HumanMessage(content="My landlord won't return my security deposit."),
        ]
        brief = "Research the landlord security deposit issue."
        result = append_topic_isolation_to_brief(
            brief,
            messages,
            isolate_turn=True,
            query="My landlord won't return my security deposit.",
        )
        assert "PRIOR_CONTEXT: none" in result
        assert "TOPIC_LOCK:" in result
        assert "patent illegality" not in result.lower()

    def test_enforce_adds_topic_lock(self):
        q = "Explain Section 185 of the Companies Act on loans to directors"
        result = enforce_new_topic_brief("Some brief about something", q)
        assert "TOPIC_LOCK:" in result
        assert "PRIOR_CONTEXT: none" in result
        assert "185" in result


class TestFabricatedInstitutionStrip:
    def test_strip_kadapa(self):
        text = "The Kadapa Committee extended DPDP commencement."
        cleaned = strip_fabricated_institutions(text)
        assert "kadapa" not in cleaned.lower()


class TestCitationGuardKnownCases:
    def test_blocks_known_cross_topic_name(self):
        out = guard_citation_scope(
            "TOPIC_ISOLATION: Do not reference these prior topics: arbitration patent illegality",
            "Can directors be liable under the NI Act?",
            "See Bhupesh Bhayana v. Kunal Seth for director cheque liability.",
        )
        assert "prior-topic case removed" in out.lower() or "bhupesh" not in out.lower()
