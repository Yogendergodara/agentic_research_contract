"""Tests for catastrophic Category-1 failure fixes (continuation, format, isolation, BNSS)."""

from __future__ import annotations

import re

from langchain_core.messages import AIMessage, HumanMessage

from deep_research_from_scratch.brief_isolation import (
    append_persona_to_brief,
    append_topic_isolation_to_brief,
    extract_prior_topics,
    is_follow_up_brief,
)
from deep_research_from_scratch.citation_guard import guard_citation_scope
from deep_research_from_scratch.content_gaps import detect_content_gaps
from deep_research_from_scratch.list_safety import (
    numbered_list_has_problems,
    strip_blank_list_items,
)
from deep_research_from_scratch.output_sanitizer import (
    block_fabricated_dpdp_sections,
    guard_fema_reporting_forms,
    sanitize_output,
)
from deep_research_from_scratch.prompts import (
    BNSS_TRANSITION_BLOCK,
    CITATION_SCOPE_BLOCK,
    FEMA_FDI_REPORTING_FORMS_BLOCK,
    FOREIGN_CASE_LABELING_BLOCK,
    FORMAT_INSTRUCTION_EXTRACTION_BLOCK,
    FORMAT_SELF_CHECK_BLOCK,
    PERSONA_PERSISTENCE_BLOCK,
    RESPONSE_FORMAT_PROMPT_BLOCK,
    TOPIC_ISOLATION_GATE_BLOCK,
    final_report_generation_prompt,
    research_agent_prompt,
    transform_messages_into_normal_research_topic_prompt,
    transform_messages_into_research_topic_prompt,
)
from deep_research_from_scratch.research_agent_normal import (
    _MODE1_ANSWER_PROMPT,
    _ANSWER_PROMPT,
    _continuation_is_coherent,
    _continuation_is_worthwhile,
    _build_isolated_brief,
    _flag_foreign_law,
    _is_truncated,
    enforce_format_instruction,
    should_attempt_continuation,
)
from deep_research_from_scratch.topic_validation import (
    enforce_new_topic_brief,
    extract_core_subject,
    is_self_contained_new_topic,
    validate_response_matches_query,
)


class TestIsTruncatedDisclaimerFix:
    """Missing disclaimer alone must not trigger continuation."""

    def test_long_complete_text_without_disclaimer_not_truncated(self):
        text = ("The Companies Act 2013 governs corporate affairs in India. " * 10).strip()
        assert text.endswith(".")
        assert not _is_truncated(text)

    def test_mid_sentence_still_truncated(self):
        assert _is_truncated("The court held that the")


class TestShouldAttemptContinuation:
    def test_one_line_query_blocks_continuation(self):
        query = "My neighbor is playing music at 2am. One line answer only."
        assert not should_attempt_continuation("Some partial text", query)

    def test_yes_no_query_blocks_continuation(self):
        query = "Give me a yes or no answer: is a verbal contract valid?"
        assert not should_attempt_continuation("Some partial text", query)

    def test_normal_query_allows_continuation(self):
        query = "What are the key provisions of the Arbitration Act 1996?"
        assert should_attempt_continuation("Some partial text", query)

    def test_word_limit_blocks_continuation(self):
        query = "Explain consideration in 50 words."
        assert not should_attempt_continuation("Some partial text", query)


class TestContinuationWorthwhile:
    def test_short_response_not_worthwhile(self):
        assert not _continuation_is_worthwhile("Short answer here.")

    def test_with_disclaimer_not_worthwhile(self):
        text = "A" * 400 + " consult a qualified Indian lawyer for advice."
        assert not _continuation_is_worthwhile(text)

    def test_long_without_disclaimer_worthwhile(self):
        text = "The arbitration framework in India is governed by " + "detail " * 60
        assert _continuation_is_worthwhile(text)

    def test_single_blank_item_not_worthwhile(self):
        text = (
            "The framework includes several grounds. " * 8
            + "\n1. First point.\n2. [Analysis of this point continues — query for more detail]"
        )
        assert not _continuation_is_worthwhile(text)


class TestContinuationCoherent:
    def test_rejects_new_numbered_list(self):
        original = "1. First ground\n2. Second ground is about"
        cont = "1. Entirely new section on bail law."
        assert not _continuation_is_coherent(original, cont)

    def test_rejects_new_heading(self):
        original = "The award may be challenged when"
        cont = "## Analysis of Anticipatory Bail\nMore content."
        assert not _continuation_is_coherent(original, cont)

    def test_rejects_meta_commentary(self):
        original = "Section 34 provides"
        cont = "Here's the continuation of the analysis on arbitration."
        assert not _continuation_is_coherent(original, cont)

    def test_accepts_sentence_completion(self):
        original = "The award may be challenged when"
        cont = " the court finds a patent illegality in the award."
        assert _continuation_is_coherent(original, cont)

    def test_rejects_furthermore(self):
        original = "The award may be challenged when"
        cont = "Furthermore, anticipatory bail under BNSS Section 482 is available."
        assert not _continuation_is_coherent(original, cont)

    def test_rejects_over_150_words(self):
        original = "The court held that"
        cont = " ".join(["word"] * 160)
        assert not _continuation_is_coherent(original, cont)


class TestEnforceFormatInstruction:
    def test_one_line_truncates_to_first_sentence(self):
        query = "What is consideration? Answer in one line."
        text = (
            "Consideration is something of value exchanged between parties. "
            "It is essential for contract formation. "
            "Without it, agreements may be void."
        )
        result = enforce_format_instruction(text, query)
        assert "consult a qualified" in result.lower()
        content = result.split("\n\n")[0]
        assert content.count(".") <= 1

    def test_yes_no_limits_sentences(self):
        query = "Give me a yes or no: can a minor enter a contract?"
        text = (
            "No. A minor's agreement is void ab initio under Indian contract law. "
            "Section 11 of the Contract Act requires contractual capacity. "
            "Courts have consistently held minors cannot be bound."
        )
        result = enforce_format_instruction(text, query)
        sentences = [
            s
            for s in re.split(r"(?<=[.!?])\s+", result)
            if "consult a qualified" not in s.lower()
        ]
        assert len(sentences) <= 2

    def test_no_override_returns_unchanged(self):
        text = "Full memo content here."
        assert enforce_format_instruction(text, "Explain promissory estoppel") == text

    def test_brief_limits_content_to_three_sentences(self):
        text = "One. Two. Three. Four. Five."
        result = enforce_format_instruction(text, "Give me a quick answer.")
        content = result.split("\n\n")[0]
        assert len(_sentences(content)) == 3

    def test_maximum_word_limit_includes_disclaimer(self):
        text = " ".join(f"word{i}" for i in range(100))
        result = enforce_format_instruction(text, "Explain this in maximum 20 words.")
        assert len(result.split()) <= 20

    def test_exact_word_count_respects_tolerance(self):
        text = " ".join(f"word{i}" for i in range(200))
        result = enforce_format_instruction(text, "Explain this in 50 words.")
        assert len(result.split()) <= 55


def _sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.!?])\s+", text.strip()) if s]


class TestIntentOutputContract:
    def test_contract_is_mandatory_in_brief_prompts(self):
        for prompt in (
            transform_messages_into_normal_research_topic_prompt,
            transform_messages_into_research_topic_prompt,
        ):
            assert "USER_INTENT:" in prompt
            assert "OUTPUT_CONTRACT:" in prompt
            assert 'FORMAT_OVERRIDE: [exact instruction, or "none"]' in prompt
            assert "OUTPUT_CONTRACT / FORMAT_OVERRIDE > TURN_TYPE" in prompt

    def test_isolated_brief_preserves_short_contract(self):
        brief = _build_isolated_brief("Explain consideration in 50 words.")
        assert "USER_INTENT: explain" in brief
        assert "OUTPUT_CONTRACT: max_words:50" in brief
        assert "FORMAT_OVERRIDE: in 50 words" in brief

    def test_new_contract_metadata_is_sanitized(self):
        leaked = (
            "USER_INTENT: explain\nOUTPUT_CONTRACT: short\n"
            "FORMAT_OVERRIDE: quick answer\nThe legal answer."
        )
        result = sanitize_output(leaked)
        assert "USER_INTENT" not in result
        assert "OUTPUT_CONTRACT" not in result
        assert "FORMAT_OVERRIDE" not in result
        assert "The legal answer." in result


class TestTopicIsolation:
    def test_extract_prior_topics_from_assistant(self):
        messages = [
            HumanMessage(content="What is anticipatory bail?"),
            AIMessage(content="Anticipatory bail is relief under BNSS Section 482."),
            HumanMessage(content="Explain promissory estoppel"),
        ]
        topics = extract_prior_topics(messages)
        assert len(topics) == 1
        assert "anticipatory bail" in topics[0].lower()

    def test_follow_up_brief_skips_isolation(self):
        brief = "TURN_TYPE: FOLLOW_UP\nUser wants more on bail."
        assert is_follow_up_brief(brief)

    def test_new_topic_gets_isolation_line(self):
        messages = [
            HumanMessage(content="What is anticipatory bail?"),
            AIMessage(content="Anticipatory bail is relief under BNSS Section 482."),
        ]
        brief = "RETRIEVAL_MODE: 1\nThe user wants promissory estoppel explained."
        result = append_topic_isolation_to_brief(brief, messages)
        assert "TOPIC_ISOLATION:" in result
        assert "anticipatory bail" in result.lower()


class TestPromptAssertions:
    def test_format_extraction_in_transform_prompts(self):
        assert "FORMAT_OVERRIDE:" in FORMAT_INSTRUCTION_EXTRACTION_BLOCK
        assert FORMAT_INSTRUCTION_EXTRACTION_BLOCK in transform_messages_into_normal_research_topic_prompt
        assert FORMAT_INSTRUCTION_EXTRACTION_BLOCK in transform_messages_into_research_topic_prompt

    def test_topic_isolation_in_transform_prompts(self):
        assert "TOPIC ISOLATION" in TOPIC_ISOLATION_GATE_BLOCK
        assert TOPIC_ISOLATION_GATE_BLOCK in transform_messages_into_normal_research_topic_prompt
        assert TOPIC_ISOLATION_GATE_BLOCK in transform_messages_into_research_topic_prompt

    def test_one_line_rules_in_format_block(self):
        assert "one line only" in RESPONSE_FORMAT_PROMPT_BLOCK.lower()
        assert "yes or no" in RESPONSE_FORMAT_PROMPT_BLOCK.lower()

    def test_format_compliance_self_check(self):
        assert "FORMAT COMPLIANCE SELF-CHECK" in FORMAT_SELF_CHECK_BLOCK
        assert "FORMAT COMPLIANCE SELF-CHECK" in _ANSWER_PROMPT
        assert "FORMAT COMPLIANCE SELF-CHECK" in final_report_generation_prompt

    def test_bnss_mapping_in_prompts(self):
        assert "BNSS Section 482" in BNSS_TRANSITION_BLOCK
        assert "CrPC Section 438" in BNSS_TRANSITION_BLOCK
        assert BNSS_TRANSITION_BLOCK in research_agent_prompt
        assert "BNSS Section 482" in _MODE1_ANSWER_PROMPT

    def test_answer_prompt_honors_format_and_isolation(self):
        assert "FORMAT_OVERRIDE:" in _ANSWER_PROMPT
        assert "TOPIC_ISOLATION:" in _ANSWER_PROMPT
        assert "CITATION SCOPE" in _ANSWER_PROMPT
        assert "FEMA / FDI REPORTING FORMS" in _ANSWER_PROMPT
        assert "PERSONA PERSISTENCE" in _ANSWER_PROMPT


class TestNewTopicValidation:
    def test_self_contained_what_is(self):
        assert is_self_contained_new_topic("What is a debenture?")

    def test_not_self_contained_follow_up(self):
        assert not is_self_contained_new_topic("What about that clause?")

    def test_extract_core_subject(self):
        assert extract_core_subject("What is a debenture?") == "debenture"

    def test_validate_debenture_response(self):
        assert validate_response_matches_query(
            "What is a debenture?",
            "A debenture is a debt instrument issued by a company.",
        )
        assert not validate_response_matches_query(
            "What is a debenture?",
            "An NDA is a confidentiality agreement between parties.",
        )

    def test_enforce_new_topic_brief_strips_follow_up(self):
        brief = "TURN_TYPE: FOLLOW_UP\nPrior NDA discussion."
        result = enforce_new_topic_brief(brief, "What is a debenture?")
        assert "FOLLOW_UP" not in result
        assert "ANSWERING:" in result
        assert "NOT ANSWERING:" in result


class TestListSafety:
    def test_strip_blank_items_and_renumber(self):
        text = (
            "Points:\n"
            "1. Valid point about contracts.\n"
            "2. [Analysis of this point continues — query for more detail]\n"
            "4. Another valid point."
        )
        result = strip_blank_list_items(text)
        assert "[Analysis of this point" not in result
        assert "1. Valid point" in result
        assert "2. Another valid point" in result
        assert "4." not in result

    def test_numbered_list_has_problems(self):
        text = "1. A\n2. [Analysis of this point continues]\n3. C"
        assert numbered_list_has_problems(text)


class TestDpdpSanitizer:
    def test_section_8_9_replaced(self):
        text = "Breach attracts Section 8(9) penalties."
        result = block_fabricated_dpdp_sections(text)
        assert "Section 8 (general obligations)" in result
        assert "8(9)" not in result

    def test_section_16_3_plus_replaced(self):
        text = "Transfers under Section 16(3+) require consent."
        result = block_fabricated_dpdp_sections(text)
        assert "Section 16" in result
        assert "16(3" not in result


class TestFemaSanitizer:
    def test_inbound_odi_corrected(self):
        text = "For inbound FDI equity issuance, file Form ODI with RBI."
        result = guard_fema_reporting_forms(text)
        assert "FC-GPR" in result

    def test_arf_discontinued(self):
        text = "Submit Form ARF within 30 days."
        result = guard_fema_reporting_forms(text)
        assert "discontinued" in result.lower()


class TestCitationScope:
    def test_prompt_markers(self):
        assert "Manipal Business Solutions" in CITATION_SCOPE_BLOCK
        assert CITATION_SCOPE_BLOCK in transform_messages_into_normal_research_topic_prompt
        assert CITATION_SCOPE_BLOCK in final_report_generation_prompt

    def test_guard_removes_prior_topic_case(self):
        brief = (
            "TOPIC_ISOLATION: Do not reference these prior topics: "
            "NDA confidentiality Manipal Business Solutions"
        )
        content = "As in Manipal Business Solutions, confidentiality applies."
        result = guard_citation_scope(brief, "What is a debenture?", content)
        assert "prior-topic case removed" in result.lower()


class TestForeignCaseFlagging:
    def test_getty_images_triggers_warning(self):
        content = "Getty Images v. Stability AI held that training may infringe copyright."
        result = _flag_foreign_law(content, [])
        assert "Foreign Law Warning" in result

    def test_foreign_labeling_in_prompts(self):
        assert "Getty Images" in FOREIGN_CASE_LABELING_BLOCK
        assert FOREIGN_CASE_LABELING_BLOCK in research_agent_prompt


class TestPersonaPersistence:
    def test_prompt_markers(self):
        assert "PERSONA PERSISTENCE" in PERSONA_PERSISTENCE_BLOCK
        assert PERSONA_PERSISTENCE_BLOCK in transform_messages_into_research_topic_prompt

    def test_append_persona_to_brief(self):
        brief = "RETRIEVAL_MODE: 1\nExplain contract law."
        result = append_persona_to_brief(brief, "judge")
        assert "PERSONA REQUESTED: judge" in result


class TestContentGaps:
    def test_detects_incomplete_case_citation(self):
        gaps = detect_content_gaps("In Manipal Business")
        assert gaps

    def test_mode3_fallback_prompt_depth(self):
        assert "PERSONA REQUESTED" in _ANSWER_PROMPT
        assert "RETRIEVAL_MODE" in _MODE1_ANSWER_PROMPT


class TestFemaPromptMarkers:
    def test_fema_in_researcher_prompt(self):
        assert "FC-GPR" in FEMA_FDI_REPORTING_FORMS_BLOCK
        assert FEMA_FDI_REPORTING_FORMS_BLOCK in research_agent_prompt
