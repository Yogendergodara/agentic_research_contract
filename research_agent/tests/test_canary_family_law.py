"""Family-law depth canaries — leading cases and statute validators."""

from __future__ import annotations

from research_agent.leading_case_seeds import leading_case_search_terms
from research_agent.research_agent_normal import _get_topic_checklist
from research_agent.statute_knowledge import (
    grandparent_visitation_ok,
    live_in_danial_latifi_ban_ok,
    sma_succession_ok,
)


class TestFamilyLeadingCases:
    def test_live_in_seeds_velusamy_indra_sarma(self):
        terms = leading_case_search_terms(
            "Is a live-in partner entitled to maintenance in India?"
        )
        blob = " ".join(terms).lower()
        assert "velusamy" in blob
        assert "indra sarma" in blob

    def test_promissory_estoppel_seed(self):
        terms = leading_case_search_terms("Explain promissory estoppel")
        assert any("padampat" in t.lower() for t in terms)

    def test_implead_razia_begum(self):
        terms = leading_case_search_terms("How do I implead a necessary party?")
        assert any("razia" in t.lower() for t in terms)

    def test_pasl_wind_foreign_seat(self):
        terms = leading_case_search_terms(
            "Can two Indian parties choose a foreign seat of arbitration?"
        )
        assert any("pasl" in t.lower() for t in terms)

    def test_force_majeure_energy_watchdog(self):
        terms = leading_case_search_terms(
            "Force majeure and COVID lockdown treatment of contracts"
        )
        blob = " ".join(terms).lower()
        assert "energy watchdog" in blob or "halliburton" in blob


class TestFamilyValidators:
    def test_live_in_danial_latifi_banned(self):
        assert not live_in_danial_latifi_ban_ok(
            "Live-in partner maintenance claim",
            "Rely on Danial Latifi for live-in maintenance rights.",
        )

    def test_sma_succession_ok(self):
        assert sma_succession_ok(
            "Succession under Special Marriage Act",
            "Special Marriage Act Section 21 continues Hindu Succession Act when both parties are Hindu.",
        )

    def test_grandparent_no_automatic_right(self):
        assert not grandparent_visitation_ok(
            "Do grandparents have visitation rights?",
            "Grandparents are automatically entitled to visitation under Indian law.",
        )


class TestFamilyChecklist:
    def test_family_checklist_injected(self):
        block = _get_topic_checklist("Research live-in maintenance and custody under family law")
        assert "FAMILY LAW" in block
        assert "Velusamy" in block or "Indra Sarma" in block
