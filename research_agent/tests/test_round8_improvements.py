"""Round 8 — generic system improvements: truncation, intent, citation, format.

Covers:
- Dynamic per-mode token allocation (_answer_max_tokens)
- Truncation detection (_is_truncated) and graceful close (_apply_truncation_guard)
- Sanitizer Group 14 (garbled URL fragments) and Group 12 inline verify flag
- REFORMAT / CORRECTION intent plumbing (prompts + graph routing)
- New prompt blocks: RESPONSE COMPLETENESS, SCOPE ANCHORING, SECTOR CONTEXT,
  FORMAT INSTRUCTION COMPLIANCE, STATUTE VERIFICATION PROTOCOL, COMMENCEMENT STATUS
- Prior-round regression guards on prompt content
"""

from deep_research_from_scratch.config import config as app_config
from deep_research_from_scratch.output_sanitizer import sanitize_output
from deep_research_from_scratch.prompts import (
    FORMAT_SELF_CHECK_BLOCK,
    RESPONSE_COMPLETENESS_BLOCK,
    RESPONSE_FORMAT_PROMPT_BLOCK,
    final_report_generation_prompt,
    research_agent_prompt,
    transform_messages_into_normal_research_topic_prompt,
    transform_messages_into_research_topic_prompt,
)
from deep_research_from_scratch.research_agent_normal import (
    _ANSWER_PROMPT,
    _REFORMAT_PROMPT,
    _answer_max_tokens,
    _append_sources_section,
    _apply_truncation_guard,
    _is_truncated,
    _route_after_brief,
)
from deep_research_from_scratch.source_registry import RetrievedSource


# ── Truncation detection ────────────────────────────────────────────────────────

DISCLAIMER = (
    "\n\n*This is AI-assisted legal research. It does not constitute legal advice. "
    "Verify citations independently and consult a qualified Indian lawyer before "
    "acting on this information.*"
)


class TestIsTruncated:
    def test_mid_sentence_is_truncated(self):
        assert _is_truncated("The court held that the")

    def test_dangling_bold_is_truncated(self):
        assert _is_truncated("The rule is **mandatory and applies." + DISCLAIMER + "**x")
        assert _is_truncated("Some text with **unclosed bold.")

    def test_trailing_table_pipe_is_truncated(self):
        assert _is_truncated("| Section | Penalty |\n| 33 |")

    def test_trailing_open_bracket_is_truncated(self):
        assert _is_truncated("As held in (")
        assert _is_truncated("As held in [")

    def test_bare_heading_marker_is_truncated(self):
        assert _is_truncated("Analysis follows.\n##")

    def test_long_text_without_disclaimer_not_truncated_if_complete(self):
        text = ("The Companies Act 2013 governs corporate affairs in India. " * 10).strip()
        assert len(text) > 300
        assert text.endswith(".")
        assert not _is_truncated(text)

    def test_complete_short_text_is_not_truncated(self):
        assert not _is_truncated("Theft is defined in Section 378 IPC.")

    def test_complete_long_text_with_disclaimer_is_not_truncated(self):
        text = (
            "The Companies Act 2013 governs corporate affairs in India. " * 10
        ).strip() + DISCLAIMER
        assert not _is_truncated(text)

    def test_final_numbered_item_mid_sentence_is_truncated(self):
        text = "Steps:\n1. File the petition.\n2. Serve notice on the"
        assert _is_truncated(text)

    def test_empty_is_truncated(self):
        assert _is_truncated("")


class TestTruncationGuard:
    def test_closes_dangling_bold(self):
        out = _apply_truncation_guard("Some **unclosed bold text")
        assert out.count("**") % 2 == 0

    def test_appends_notice_and_disclaimer_on_mid_sentence(self):
        out = _apply_truncation_guard("The court held that the")
        assert "[Response truncated" in out
        assert "AI-assisted legal research" in out

    def test_complete_text_gets_no_notice(self):
        out = _apply_truncation_guard("Complete answer." + DISCLAIMER)
        assert "[Response truncated" not in out


# ── Dynamic token allocation ────────────────────────────────────────────────────

class TestAnswerMaxTokens:
    def test_mode_budgets(self):
        assert _answer_max_tokens(1) == app_config.NORMAL_MODE1_ANSWER_MAX_TOKENS
        assert _answer_max_tokens(2) == app_config.NORMAL_MODE2_ANSWER_MAX_TOKENS
        assert _answer_max_tokens(3) == app_config.NORMAL_MODE3_ANSWER_MAX_TOKENS

    def test_unknown_mode_falls_back(self):
        assert _answer_max_tokens(None) == app_config.NORMAL_ANSWER_MAX_TOKENS
        assert _answer_max_tokens(99) == app_config.NORMAL_ANSWER_MAX_TOKENS

    def test_mode3_exceeds_mode2(self):
        assert _answer_max_tokens(3) > _answer_max_tokens(2) > _answer_max_tokens(1)


# ── Sanitizer: Group 14 garbled URLs + Group 12 verify flag ─────────────────────

class TestGarbledUrlFragments:
    def test_searchradio_fragment_removed(self):
        out = sanitize_output("See the statute page searchradio=simple&title=Rules for detail.")
        assert "searchradio=" not in out

    def test_india_code_already_registered_removed(self):
        out = sanitize_output("Source: India Code: Already Registered+Under+The+Act page.")
        assert "Already Registered" not in out

    def test_plus_rules_fragment_removed(self):
        out = sanitize_output("Cited from Prevention+Rules,+2014+related page.")
        assert "+Rules,+2014" not in out

    def test_clean_legal_text_untouched(self):
        text = "Section 378 IPC defines theft. The penalty appears in Section 379."
        assert sanitize_output(text) == text


class TestSuspiciousCircularFlag:
    def test_fabricated_circular_gets_inline_flag(self):
        out = sanitize_output("MCA General Circular No. 1234 mandates the filing.")
        assert "[Verify this circular number]" in out

    def test_flag_not_duplicated(self):
        once = sanitize_output("MCA General Circular No. 1234 mandates the filing.")
        twice = sanitize_output(once)
        assert twice.count("[Verify this circular number]") == 1

    def test_normal_circular_reference_not_flagged(self):
        out = sanitize_output("RBI's Master Direction on Payment Aggregators (2020) applies.")
        assert "[Verify this circular number]" not in out


# ── Intent: REFORMAT / CORRECTION plumbing ──────────────────────────────────────

class TestIntentPlumbing:
    def test_reformat_in_both_transform_prompts(self):
        for prompt in (
            transform_messages_into_research_topic_prompt,
            transform_messages_into_normal_research_topic_prompt,
        ):
            assert "TURN_TYPE: REFORMAT" in prompt
            assert "TARGET FORMAT:" in prompt

    def test_correction_in_both_transform_prompts(self):
        for prompt in (
            transform_messages_into_research_topic_prompt,
            transform_messages_into_normal_research_topic_prompt,
        ):
            assert "CORRECTION APPLIED:" in prompt

    def test_reformat_brief_routes_past_researcher(self):
        state = {"research_brief": "TURN_TYPE: REFORMAT\nTARGET FORMAT: short", "messages": []}
        assert _route_after_brief(state) == "generate_normal_answer"

    def test_persona_switch_still_routes_past_researcher(self):
        state = {"research_brief": "TURN_TYPE: PERSONA_SWITCH\nPERSONA REQUESTED: judge", "messages": []}
        assert _route_after_brief(state) == "generate_normal_answer"

    def test_reformat_prompt_has_format_rules(self):
        for fmt in ("short", "table", "steps", "plain"):
            assert f"- {fmt}:" in _REFORMAT_PROMPT
        assert "Maximum 250 words" in _REFORMAT_PROMPT


# ── New prompt blocks present and composed ──────────────────────────────────────

class TestNewPromptBlocks:
    def test_response_completeness_in_composed_prompts(self):
        assert "RESPONSE COMPLETENESS" in RESPONSE_COMPLETENESS_BLOCK
        assert "PRIORITY 1 (always complete)" in _ANSWER_PROMPT
        assert "PRIORITY 1 (always complete)" in final_report_generation_prompt

    def test_scope_anchoring_in_both_transform_prompts(self):
        for prompt in (
            transform_messages_into_research_topic_prompt,
            transform_messages_into_normal_research_topic_prompt,
        ):
            assert "SCOPE ANCHORING" in prompt
            assert "NOT ANSWERING:" in prompt

    def test_sector_context_in_transform_and_response_blocks(self):
        for prompt in (
            transform_messages_into_research_topic_prompt,
            transform_messages_into_normal_research_topic_prompt,
        ):
            assert "SECTOR CONTEXT PRESERVATION" in prompt
        assert "SECTOR CONTEXT PRESERVATION" in RESPONSE_FORMAT_PROMPT_BLOCK

    def test_format_instruction_compliance_in_shared_block(self):
        assert "FORMAT INSTRUCTION COMPLIANCE" in RESPONSE_FORMAT_PROMPT_BLOCK
        assert "Maximum 250 words" in RESPONSE_FORMAT_PROMPT_BLOCK
        # Shared block reaches both writers
        assert "FORMAT INSTRUCTION COMPLIANCE" in _ANSWER_PROMPT
        assert "FORMAT INSTRUCTION COMPLIANCE" in final_report_generation_prompt

    def test_statute_verification_protocol_in_research_prompt(self):
        assert "STATUTE VERIFICATION PROTOCOL" in research_agent_prompt
        assert "STEP 1 — TOPIC CHECK" in research_agent_prompt
        assert "STATUTE VERIFICATION PROTOCOL" in final_report_generation_prompt

    def test_commencement_status_block_in_research_prompt(self):
        assert "COMMENCEMENT STATUS" in research_agent_prompt
        assert "phased" in research_agent_prompt.lower()

    def test_intent_self_check_in_format_block(self):
        assert "INTENT AND SCOPE SELF-CHECK" in FORMAT_SELF_CHECK_BLOCK
        assert "conversation_history[-2]" in FORMAT_SELF_CHECK_BLOCK


# ── Conciseness: length bands + conditional Table of Authorities ────────────────

def _make_source(i: int, source_type: str = "indiankanoon") -> RetrievedSource:
    return RetrievedSource(
        url=f"https://indiankanoon.org/doc/{1000 + i}/",
        title=f"Case {i} v State",
        source_type=source_type,
        authority_tier="primary",
        fetched=True,
    )


class TestConcisenessMandate:
    def test_length_bands_in_shared_block(self):
        assert "CONCISENESS MANDATE" in RESPONSE_FORMAT_PROMPT_BLOCK
        assert "MIN 30–80 words" in RESPONSE_FORMAT_PROMPT_BLOCK
        assert "MIN 100–250 words" in RESPONSE_FORMAT_PROMPT_BLOCK
        assert "MIN 300–600 words" in RESPONSE_FORMAT_PROMPT_BLOCK
        # Reaches both writers via composition
        assert "CONCISENESS MANDATE" in _ANSWER_PROMPT
        assert "CONCISENESS MANDATE" in final_report_generation_prompt

    def test_toa_earns_its_place_rules(self):
        assert "ONLY WHEN IT EARNS ITS PLACE" in RESPONSE_FORMAT_PROMPT_BLOCK
        assert "FILTER 0" in final_report_generation_prompt

    def test_deep_memo_length_band(self):
        assert "MIN band" in final_report_generation_prompt
        assert "2,000–3,500 words" in final_report_generation_prompt
        # Old unconditional 5,000-10,000 word mandate is gone
        assert "5,000–10,000 words" not in final_report_generation_prompt


class TestConditionalSourcesSection:
    def test_few_sources_get_compact_footer(self):
        sources = [_make_source(1), _make_source(2)]
        body = "Held in [Indian Kanoon:1]. Confirmed in [Indian Kanoon:2]."
        out = _append_sources_section(body, sources, retrieval_mode=3)
        assert "### Sources" in out
        assert "## Table of Authorities" not in out
        assert "Case 1 v State" in out

    def test_mode2_always_compact_even_with_many_sources(self):
        sources = [_make_source(i) for i in range(1, 6)]
        body = " ".join(f"Point [Indian Kanoon:{i}]." for i in range(1, 6))
        out = _append_sources_section(body, sources, retrieval_mode=2)
        assert "### Sources" in out
        assert "## Table of Authorities" not in out

    def test_mode3_with_four_plus_cited_gets_full_table(self):
        sources = [_make_source(i) for i in range(1, 6)]
        body = " ".join(f"Point [Indian Kanoon:{i}]." for i in range(1, 6))
        out = _append_sources_section(body, sources, retrieval_mode=3)
        assert "## Table of Authorities" in out

    def test_no_citations_appends_nothing(self):
        sources = [_make_source(1)]
        body = "A plain answer with no inline citations."
        out = _append_sources_section(body, sources, retrieval_mode=3)
        assert out == body


# ── Prior-round regression guards ───────────────────────────────────────────────

class TestPriorRoundRegressions:
    def test_high_risk_sections_survive(self):
        for marker in (
            "34(2A)",                 # Arbitration patent illegality
            "Sections 241–246",       # Oppression (not Section 18)
            "₹1 crore",               # IBC threshold
            "SBEB and Sweat Equity",  # SEBI 2021 regulations
            "1 October 2018",         # Specific Relief amendment
            "K. Veeraswami",          # HC judge prosecution framework
        ):
            assert marker in final_report_generation_prompt, f"missing: {marker}"

    def test_gst_audit_removal_added(self):
        assert "35(5)" in final_report_generation_prompt
        assert "35(5)" in research_agent_prompt

    def test_conversation_isolation_survives(self):
        for prompt in (
            transform_messages_into_research_topic_prompt,
            transform_messages_into_normal_research_topic_prompt,
        ):
            assert "CONVERSATION ISOLATION" in prompt
