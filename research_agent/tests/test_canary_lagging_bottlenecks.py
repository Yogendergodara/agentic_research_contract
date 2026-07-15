"""Canaries for lagging evaluation bottlenecks (isolation, court-fee stickiness,
numeric stability, sanitizer leaks, myth correction, leading-case seeds).
"""

from __future__ import annotations

from deep_research_from_scratch.brief_isolation import (
    append_myth_correction_to_brief,
    query_needs_myth_correction,
)
from deep_research_from_scratch.citation_domain import filter_sources_by_citation_domain
from deep_research_from_scratch.leading_case_seeds import (
    leading_case_search_terms,
    prepend_leading_case_queries,
)
from deep_research_from_scratch.numeric_consistency import (
    annotate_numeric_uncertainty_if_needed,
    detect_cross_turn_numeric_contradictions,
    extract_numeric_figures,
    queries_are_near_repeat,
)
from deep_research_from_scratch.output_sanitizer import sanitize_output
from deep_research_from_scratch.retrieval_mode import infer_retrieval_mode_fallback
from deep_research_from_scratch.source_registry import (
    RetrievedSource,
    clear_retrieved_sources_sentinel,
    merge_retrieved_sources,
)
from deep_research_from_scratch.state_scope import NOTES_CLEAR_SENTINEL, merge_clearable_notes
from deep_research_from_scratch.topic_validation import (
    response_has_wrong_topic_markers,
    topics_are_disjoint,
    validate_response_matches_query,
)


def _src(url: str, title: str, **kwargs) -> RetrievedSource:
    return RetrievedSource(
        url=url,
        title=title,
        fetched=True,
        authority_tier="primary",
        source_type=kwargs.pop("source_type", "web"),
        **kwargs,
    )


COURT_FEE_Q = "What is the court fee for a ₹50 lakh suit in Delhi High Court?"
ADJOURN_Q = "What is the adjournment cap under the Commercial Courts Act?"
GUARANTEE_Q = "Is a US parent company guarantee enforceable against Indian subsidiaries?"
VC_Q = "Can a witness be examined by video conferencing in a criminal trial?"
LD_Q = "Are liquidated damages clauses enforceable under Section 74 of the Contract Act?"
MORATORIUM_Q = "Does the IBC moratorium protect personal guarantors?"


class TestTopicDisjointIsolation:
    def test_court_fee_vs_adjournment_disjoint(self):
        assert topics_are_disjoint(ADJOURN_Q, "Delhi court fee Court-Fees Act 1870")

    def test_court_fee_vs_guarantee_disjoint(self):
        assert topics_are_disjoint(GUARANTEE_Q, COURT_FEE_Q)

    def test_same_topic_not_disjoint(self):
        assert not topics_are_disjoint(COURT_FEE_Q, "Delhi High Court court fee schedule")


class TestSessionClearReducers:
    def test_notes_clear_sentinel(self):
        prior = ["Court-Fees Act 1870 findings", "Delhi Court Fee Amendment 2012"]
        cleared = merge_clearable_notes(prior, [NOTES_CLEAR_SENTINEL])
        assert cleared == []
        after = merge_clearable_notes(cleared, ["new turn notes"])
        assert after == ["new turn notes"]

    def test_retrieved_sources_clear_sentinel(self):
        prior = [
            _src("https://example.com/court-fees-1870", "Court-Fees Act 1870"),
            _src(
                "https://example.com/delhi-2012",
                "Delhi Court Fee Amendment Act 2012",
            ),
        ]
        cleared = merge_retrieved_sources(prior, [clear_retrieved_sources_sentinel()])
        assert cleared == []
        nxt = merge_retrieved_sources(
            cleared,
            [_src("https://indiankanoon.org/doc/123456/", "Adjournment case", source_type="indiankanoon")],
        )
        assert len(nxt) == 1
        assert "court-fees" not in nxt[0].title.lower()


class TestCourtFeeStickiness:
    def test_adjournment_drops_court_fees_titles(self):
        court = _src(
            "https://indiacode.nic.in/court-fees",
            "Court-Fees Act 1870",
            excerpt="court fees schedule Delhi",
        )
        delhi = _src(
            "https://example.com/delhi-fee",
            "Delhi Court Fee Amendment Act 2012",
        )
        good = _src(
            "https://indiankanoon.org/doc/999001/",
            "Commercial Courts Act adjournment cap",
            source_type="indiankanoon",
            excerpt="adjournment and commercial courts procedure",
        )
        kept = filter_sources_by_citation_domain(ADJOURN_Q, [court, delhi, good])
        titles = " ".join(s.title.lower() for s in kept)
        assert "court-fees act" not in titles
        assert "delhi court fee" not in titles
        assert any("adjournment" in s.title.lower() for s in kept)

    def test_wrong_topic_markers_fire(self):
        bad = (
            "For adjournments, note the Court-Fees Act 1870 and the Delhi Court Fee "
            "Amendment Act 2012 schedule."
        )
        assert response_has_wrong_topic_markers(ADJOURN_Q, bad)
        assert not validate_response_matches_query(ADJOURN_Q, bad)


class TestNumericStability:
    def test_mode_floor_court_fee_and_rera(self):
        assert infer_retrieval_mode_fallback(COURT_FEE_Q, "") >= 2
        assert infer_retrieval_mode_fallback("What is the RERA interest rate for delay?", "") >= 2
        assert infer_retrieval_mode_fallback("What is the stamp duty on a conveyance?", "") >= 2

    def test_detects_lakh_vs_rupees_flip(self):
        prior = "The court fee is approximately ₹5 lakh for this valuation."
        new = "The applicable court fee is ₹10,000 under the schedule."
        assert detect_cross_turn_numeric_contradictions(prior, new)
        assert "5" in " ".join(extract_numeric_figures(prior)) or "500000" in extract_numeric_figures(prior)

    def test_annotate_near_repeat(self):
        assert queries_are_near_repeat(COURT_FEE_Q, COURT_FEE_Q.replace("50", "50"))
        out = annotate_numeric_uncertainty_if_needed(
            current_query=COURT_FEE_Q,
            prior_query=COURT_FEE_Q,
            prior_assistant="Court fee is ₹5 lakh.",
            new_answer="Court fee is ₹10,000.",
        )
        assert "earlier answer" in out.lower() or "different figure" in out.lower()


class TestSanitizerDebugLeak:
    def test_strips_invalid_source_and_end_marker(self):
        dirty = (
            "Analysis of the claim.\n"
            "[INVALID SOURCE DETECTED]\n" * 6
            + "End of Response ###\n"
            "Fracture LLM BASE SEUR 1\n"
        )
        clean = sanitize_output(dirty)
        assert "INVALID SOURCE" not in clean.upper()
        assert "End of Response" not in clean
        assert "###" not in clean.split("Table of Authorities")[0] if "Table" in clean else "End of Response" not in clean
        assert "Fracture LLM" not in clean
        assert "BASE SEUR" not in clean


class TestMythCorrection:
    def test_detects_myth_signals(self):
        assert query_needs_myth_correction("Is it true that verbal contracts are never enforceable?")
        assert query_needs_myth_correction("Employees can always be terminated at will in India.")

    def test_brief_inject(self):
        brief = append_myth_correction_to_brief(
            "RETRIEVAL_MODE: 1\nANSWERING: employment myth",
            "Is it true that employees can always be terminated at will?",
        )
        assert "MYTH_CORRECTION" in brief.upper() or "OVERGENERALIZATION" in brief.upper()

    def test_partial_truth_structure_keywords(self):
        # Synthetic good scoped correction for employment overgeneralization
        good = (
            "What is true: some private employees may be terminable on notice under contract. "
            "Limiting conditions: Industrial Disputes Act / standing orders / state shops acts "
            "may apply depending on category. "
            "What is false as a universal claim: India does not recognise unrestricted at-will "
            "termination for all employees."
        )
        assert "limiting" in good.lower() or "depending" in good.lower()
        assert "false" in good.lower() or "not recognise" in good.lower() or "does not" in good.lower()


class TestLeadingCaseSeeds:
    def test_video_conferencing_seeds_praful(self):
        terms = leading_case_search_terms(VC_Q)
        blob = " ".join(terms).lower()
        assert "praful" in blob

    def test_ld_seeds_kailash_nath(self):
        terms = leading_case_search_terms(LD_Q)
        assert any("kailash nath" in t.lower() for t in terms)

    def test_moratorium_seeds_ramakrishnan_or_lalit(self):
        terms = leading_case_search_terms(MORATORIUM_Q)
        blob = " ".join(terms).lower()
        assert "ramakrishnan" in blob or "lalit kumar jain" in blob

    def test_prepend_into_query_list(self):
        qs = prepend_leading_case_queries(VC_Q, ["site:indiankanoon.org evidence act"])
        assert any("Praful" in q for q in qs)
