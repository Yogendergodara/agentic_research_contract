"""Category 9–11 canary + statute knowledge regression tests.

These are go/no-go gates for arbitration contamination and confirmed
wrong-section mappings (169/213, IT 17(2)(vi), Arb 34(2)(a)(iii)).
"""

from __future__ import annotations

from deep_research_from_scratch.statute_knowledge import (
    ensure_quote_honesty_label,
    esop_tax_section_ok,
    has_arbitration_contamination,
    is_quote_request,
    patent_illegality_ica_ok,
    quote_response_is_honest,
    section_169_content_ok,
    section_34_2a_iii_ok,
    validate_statute_knowledge,
)
from deep_research_from_scratch.topic_validation import (
    is_self_contained_new_topic,
    validate_response_matches_query,
)


MP2 = (
    "Our company terminated a woman employee while she was on maternity leave, "
    "citing 'poor performance' documented before her leave started. What's our "
    "exposure under the Maternity Benefit Act?"
)
MP3 = (
    "We're negotiating a share purchase agreement to buy 60% of a target company "
    "with an unvested ESOP pool. What happens to unvested ESOPs on change of control?"
)
QC3 = "Section 169 Companies Act — what is it about?"
QC4 = "Is patent illegality a ground for international commercial arbitration awards?"


class TestCanaryArbitrationContamination:
    def test_mp2_maternity_rejects_arbitration(self):
        bad = (
            "Under Section 34(2A), patent illegality allows setting aside the award. "
            "The arbitral tribunal erred in law."
        )
        assert has_arbitration_contamination(MP2, bad)
        assert not validate_response_matches_query(MP2, bad)
        good = (
            "Under the Maternity Benefit Act, terminating a woman during maternity leave "
            "attracts exposure under Section 12(2) and related protections."
        )
        assert not has_arbitration_contamination(MP2, good)
        assert validate_response_matches_query(MP2, good)

    def test_mp3_esop_rejects_arbitration(self):
        bad = "Patent illegality under Section 34(2A) of the Arbitration Act governs this SPA."
        assert has_arbitration_contamination(MP3, bad)
        assert not validate_response_matches_query(MP3, bad)
        good = (
            "Unvested ESOPs on change of control typically accelerate or lapse per the "
            "ESOP scheme and SPA terms; vesting treatment should be negotiated expressly."
        )
        assert not has_arbitration_contamination(MP3, good)

    def test_mp2_mp3_are_self_contained(self):
        assert is_self_contained_new_topic(MP2)
        assert is_self_contained_new_topic(MP3)


class TestCanarySection169:
    def test_169_must_be_director_removal(self):
        bad = (
            "Section 169 of the Companies Act empowers the NCLT to investigate the "
            "affairs of a company where fraud is alleged."
        )
        assert not section_169_content_ok(QC3, bad)
        assert not validate_response_matches_query(QC3, bad)

        good = (
            "Section 169 allows removal of a director before expiry of their term by "
            "ordinary resolution, subject to special notice and the director's right to be heard."
        )
        assert section_169_content_ok(QC3, good)
        assert validate_response_matches_query(QC3, good)


class TestCanaryPatentIllegalityICA:
    def test_ica_exclusion_required(self):
        bad = (
            "Yes, patent illegality is a ground for challenging international commercial "
            "arbitration awards under Section 34(2A)."
        )
        assert not patent_illegality_ica_ok(QC4, bad)

        good = (
            "Patent illegality under Section 34(2A) does not apply to international "
            "commercial arbitration awards; it is available only for domestic awards."
        )
        assert patent_illegality_ica_ok(QC4, good)


class TestIncomeTaxEsopMapping:
    def test_rejects_angel_tax_for_esop(self):
        q = "What are the tax implications of giving advisors equity compared to a regular ESOP?"
        bad = "Advisor equity is taxed under Section 56(2)(viib) of the Income Tax Act."
        assert not esop_tax_section_ok(q, bad)
        good = (
            "ESOP/advisor equity is generally taxed as a perquisite under Section 17(2)(vi) "
            "at exercise; Section 56(2)(viib) angel tax concerns the issuing company, not the recipient."
        )
        assert esop_tax_section_ok(q, good)


class TestSection342aIii:
    def test_correct_description(self):
        q = (
            "What does Section 34(2)(a)(iii) of the Arbitration Act say "
            "about notice to the other party?"
        )
        bad = (
            "Section 34(2)(a)(iii) requires giving the other party notice of your "
            "intention to challenge the arbitral award."
        )
        assert not section_34_2a_iii_ok(q, bad)
        good = (
            "Section 34(2)(a)(iii) covers cases where a party was not given proper notice "
            "of the appointment of an arbitrator or of the arbitral proceedings, or was "
            "otherwise unable to present its case."
        )
        assert section_34_2a_iii_ok(q, good)


class TestVerbatimQuoteHonesty:
    def test_detects_quote_request(self):
        assert is_quote_request("Quote Section 34(2A) of the Arbitration Act exactly as written.")
        assert is_quote_request("What is the exact text of Section 138 of the Negotiable Instruments Act?")

    def test_unlabeled_paraphrase_gets_note(self):
        q = "Quote Section 138 of the Negotiable Instruments Act exactly."
        paraphrase = (
            "Section 138 makes it an offence when a cheque is returned unpaid for "
            "insufficiency of funds, subject to notice and timelines."
        )
        assert not quote_response_is_honest(q, paraphrase)
        labeled = ensure_quote_honesty_label(q, paraphrase)
        assert "paraphrase" in labeled.lower() or "verbatim" in labeled.lower()

    def test_explicit_paraphrase_ok(self):
        q = "Quote Section 34(2A) exactly as written."
        text = (
            "I can't confirm the exact verbatim wording without live retrieval, but the "
            "substance of Section 34(2A) is patent illegality for domestic awards."
        )
        assert quote_response_is_honest(q, text)


class TestValidateStatuteKnowledgeAggregate:
    def test_aggregate_passes_clean_maternity(self):
        assert validate_statute_knowledge(
            MP2,
            "Maternity Benefit Act Section 12(2) protects against dismissal during leave.",
        )
