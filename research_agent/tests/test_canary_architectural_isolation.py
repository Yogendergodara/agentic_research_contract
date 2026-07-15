"""Architectural isolation / numeric authority / myth / leading-case canaries."""

from __future__ import annotations

from deep_research_from_scratch.leading_case_validation import (
    corpus_has_leading_case,
    gapfill_search_queries,
    leading_case_present_ok,
    needs_leading_case_gapfill,
    required_leading_case_names,
)
from deep_research_from_scratch.myth_validation import validate_myth_structure
from deep_research_from_scratch.numeric_authority import (
    clear_answer_cache,
    enforce_numeric_authority,
    figures_supported_by_corpus,
    get_cached_answer,
    is_rate_or_fee_query,
    schedule_first_search_queries,
    store_cached_answer,
)
from deep_research_from_scratch.source_registry import RetrievedSource
from deep_research_from_scratch.state_scope import NOTES_CLEAR_SENTINEL, merge_clearable_notes
from deep_research_from_scratch.topic_validation import (
    prior_user_topic_from_messages,
    should_isolate_turn,
    topics_are_disjoint,
    validate_response_matches_query,
)


COURT_FEE = "What is the court fee for a ₹50 lakh suit in Delhi High Court?"
ADJOURN = "What is the adjournment cap under the Commercial Courts Act?"
GUARANTEE = "Is a US parent company guarantee enforceable in India?"
VC = "Can a witness be examined by video conferencing in a criminal trial?"
LD = "Are liquidated damages clauses enforceable under Section 74?"
MYTH_VERBAL = "Is it true that verbal contracts are never enforceable in India?"
MYTH_AT_WILL = "Is it true that employees can always be terminated at will in India?"


class TestIngressIsolationDecision:
    def test_isolate_court_fee_to_adjournment_empty_lock(self):
        assert should_isolate_turn(
            ADJOURN, prior_user=COURT_FEE, topic_lock="", reset_pending=False
        )

    def test_isolate_court_fee_to_guarantee(self):
        assert should_isolate_turn(GUARANTEE, prior_user=COURT_FEE, topic_lock="")

    def test_disjoint_helper(self):
        assert topics_are_disjoint(ADJOURN, COURT_FEE)

    def test_prior_user_from_messages(self):
        class M:
            def __init__(self, typ, content):
                self.type = typ
                self.content = content

        msgs = [M("human", COURT_FEE), M("ai", "fee is X"), M("human", ADJOURN)]
        assert prior_user_topic_from_messages(msgs) == COURT_FEE


class TestNumericAuthority:
    def test_is_rate_query(self):
        assert is_rate_or_fee_query(COURT_FEE)
        assert is_rate_or_fee_query("What is the RERA interest rate for delay?")

    def test_schedule_first_prepends_official(self):
        qs = schedule_first_search_queries(COURT_FEE, ["site:indiankanoon.org fee"])
        assert any("egazette" in q or "indiacode" in q or "delhihighcourt" in q for q in qs)
        assert qs[0] != "site:indiankanoon.org fee"

    def test_figure_gate_fails_without_corpus(self):
        answer = "The court fee is ₹5 lakh for this valuation."
        corpus = "General discussion of court procedure without amounts."
        assert not figures_supported_by_corpus(answer, corpus)
        out, ok = enforce_numeric_authority(answer, corpus, query=COURT_FEE)
        assert not ok
        assert "UNVERIFIED" in out or "schedule not retrieved" in out.lower()

    def test_figure_gate_passes_when_in_corpus(self):
        answer = "The schedule provides a fee of ₹10,000."
        corpus = "Court fee schedule: valuation bracket attracts ₹10,000."
        assert figures_supported_by_corpus(answer, corpus)
        out, ok = enforce_numeric_authority(answer, corpus, query=COURT_FEE)
        assert ok
        assert out == answer

    def test_answer_cache_near_repeat(self):
        clear_answer_cache("sess-test")
        store_cached_answer("sess-test", COURT_FEE, "Fee is ₹10,000 per schedule [India Code:1].")
        hit = get_cached_answer(
            "sess-test",
            "What is the court fee for a 50 lakh suit in Delhi High Court?",
        )
        assert hit is not None
        assert "10,000" in hit
        clear_answer_cache("sess-test")


class TestMythStructure:
    def test_flat_denial_fails(self):
        bad = "No. Verbal contracts are never enforceable."
        assert not validate_myth_structure(MYTH_VERBAL, bad)
        assert not validate_response_matches_query(MYTH_VERBAL, bad)

    def test_scoped_correction_passes(self):
        good = (
            "What is true: oral agreements can be enforceable when essentials of a contract "
            "exist under the Indian Contract Act. "
            "Limiting conditions: proof is harder without writing; certain contracts must be "
            "written or registered. "
            "What is false as a universal claim: it is a myth that verbal contracts are never enforceable."
        )
        assert validate_myth_structure(MYTH_VERBAL, good)

    def test_at_will_needs_scoping(self):
        bad = "Yes, employees can always be terminated at will."
        assert not validate_myth_structure(MYTH_AT_WILL, bad)
        good = (
            "What is true: some private employment may end on contractual notice. "
            "Limiting conditions: Industrial Disputes Act / standing orders / state shops acts "
            "may apply depending on category. "
            "False as a universal claim: India does not recognise unrestricted at-will firing for all."
        )
        assert validate_myth_structure(MYTH_AT_WILL, good)


class TestLeadingCaseGapfill:
    def test_required_names(self):
        assert any("Praful" in n for n in required_leading_case_names(VC))
        assert any("Kailash" in n for n in required_leading_case_names(LD))

    def test_needs_gapfill_when_empty(self):
        assert needs_leading_case_gapfill(VC, [])
        qs = gapfill_search_queries(VC)
        assert any("Praful" in q for q in qs)

    def test_corpus_detects_case(self):
        src = RetrievedSource(
            url="https://indiankanoon.org/doc/123456/",
            title="Praful B. Desai v State of Maharashtra",
            excerpt="video conferencing for witness examination",
            fetched=True,
            source_type="indiankanoon",
        )
        assert corpus_has_leading_case(VC, [src])
        assert leading_case_present_ok(
            VC,
            "Praful B. Desai confirms video conferencing for examination of witnesses.",
            [src],
        )


class TestNotesClearStillWorks:
    def test_clear_sentinel(self):
        prior = ["old court fees notes"]
        assert merge_clearable_notes(prior, [NOTES_CLEAR_SENTINEL]) == []
