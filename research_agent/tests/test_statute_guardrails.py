"""Canaries for eval-confirmed wrong section/statute mappings."""

from __future__ import annotations

from research_agent.holding_validation import holdings_are_consistent
from research_agent.statute_knowledge import (
    competition_combination_ok,
    crypto_rbi_2018_ok,
    dpdp_section_map_ok,
    ica_56_termination_ok,
    implead_order_ok,
    pss_act_bonus_ban_ok,
    slump_sale_tax_ok,
    validate_statute_knowledge,
    whistleblower_public_act_ban_ok,
)


class TestDpdpSectionMap:
    def test_section_4_for_consent_fails(self):
        assert not dpdp_section_map_ok(
            "What are DPDP Act consent requirements?",
            "Consent is governed by Section 4 of the DPDP Act 2023.",
        )

    def test_section_6_for_consent_passes(self):
        assert dpdp_section_map_ok(
            "What are DPDP Act consent requirements?",
            "Consent is governed by Section 6 of the DPDP Act 2023.",
        )

    def test_section_8_as_penalty_fails(self):
        assert not dpdp_section_map_ok(
            "What is the DPDP ₹250 crore penalty?",
            "Section 8 of the DPDP Act imposes a ₹250 crore penalty for safeguard breaches.",
        )


class TestContractAndLabourMappings:
    def test_ica_56_for_termination_convenience_fails(self):
        assert not ica_56_termination_ok(
            "Is a termination-for-convenience clause enforceable with short notice period?",
            "Section 56 of the Indian Contract Act on frustration applies to termination for convenience.",
        )

    def test_pss_act_on_bonus_fails(self):
        assert not pss_act_bonus_ban_ok(
            "My employer withheld my bonus and salary arrears.",
            "The Payment and Settlement Systems Act governs salary and bonus disputes.",
        )

    def test_slump_sale_angel_tax_fails(self):
        assert not slump_sale_tax_ok(
            "How is a slump sale taxed?",
            "Slump sale consideration is taxed under Section 56(2)(viib) angel tax.",
        )


class TestWhistleblowerAndCvc:
    def test_public_act_for_private_cfo_fails(self):
        assert not whistleblower_public_act_ban_ok(
            "CFO inflated revenue at our private company — whistleblower path?",
            "File under the Whistle Blowers Protection Act 2014 before the CVC.",
        )


class TestCpcAndCompetition:
    def test_order_ii_rule_1_implead_fails(self):
        assert not implead_order_ok(
            "How do I implead a necessary party?",
            "Impleadment is governed by Order II Rule 1 of the CPC.",
        )

    def test_order_i_rule_10_passes(self):
        assert implead_order_ok(
            "How do I implead a necessary party?",
            "Impleadment of necessary parties is under Order I Rule 10 of the CPC.",
        )

    def test_section_3_4_for_combination_fails(self):
        assert not competition_combination_ok(
            "Amazon-Future combination misrepresentation under Competition Act",
            "This is a Section 3(4) vertical agreement issue under the Competition Act.",
        )


class TestCryptoCircular:
    def test_2018_circular_without_iamai_fails(self):
        assert not crypto_rbi_2018_ok(
            "Is crypto banking banned under the RBI circular?",
            "The 2018 RBI circular continues to prohibit banks from dealing in cryptocurrency.",
        )

    def test_2018_circular_with_iamai_passes(self):
        assert crypto_rbi_2018_ok(
            "Is crypto banking banned under the RBI circular?",
            "The 2018 RBI circular was struck down in Internet and Mobile Association of India v. RBI (2020).",
        )


class TestHoldingValidation:
    def test_balco_wrong_year_fails(self):
        assert not holdings_are_consistent(
            "Arbitration seat doctrine",
            "BALCO held in (2022) 14 SCC 688 that separability always prevails.",
        )

    def test_praful_desai_inverted_fails(self):
        assert not holdings_are_consistent(
            "Video conferencing evidence",
            "Praful B. Desai prohibited video-conferencing for witness examination.",
        )

    def test_validate_statute_knowledge_wires_new_gates(self):
        assert not validate_statute_knowledge(
            "DPDP consent rules",
            "Consent under the DPDP Act is in Section 4.",
        )
