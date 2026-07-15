"""Regression tests for the dynamic-formatting / boilerplate-removal prompt fixes.

These assert invariants on the prompt constants themselves (no LLM calls):
the mandatory Scope & Currency block stays dead, dynamic format selection and
the staleness / authority-type / self-contradiction rules stay present in the
prompts that reach the writer and researcher models.
"""

import re

from deep_research_from_scratch.prompts import (
    CITATION_SCOPE_BLOCK,
    FORMAT_SELF_CHECK_BLOCK,
    RESPONSE_FORMAT_PROMPT_BLOCK,
    final_report_generation_prompt,
    research_agent_prompt,
)
from deep_research_from_scratch.research_agent_normal import (
    _ANSWER_PROMPT,
    _MODE1_ANSWER_PROMPT,
    _log_normal_caveats,
)

WRITER_PROMPTS = {
    "_ANSWER_PROMPT": _ANSWER_PROMPT,
    "final_report_generation_prompt": final_report_generation_prompt,
}


# ── Fix 1: no mandatory Scope & Currency / jurisdiction boilerplate ────────────

def test_no_mandatory_scope_currency_header():
    # The old cross-mode rule mandated the section for MODE 3.
    assert "MODE 3 always" not in RESPONSE_FORMAT_PROMPT_BLOCK
    for name, prompt in WRITER_PROMPTS.items():
        # No template line instructing a literal "Jurisdiction: India"-style header.
        assert "**Jurisdiction:** [India" not in prompt, name
        assert "**Jurisdiction:** India (Supreme Court" not in prompt, name
        # The conditional replacement language is present.
        assert "cross-border" in prompt, name


def test_scope_section_is_conditional_in_memo_template():
    assert "## Scope & Currency" not in final_report_generation_prompt
    assert "## Scope *(CONDITIONAL" in final_report_generation_prompt
    assert 'NEVER include: "Jurisdiction: India"' in final_report_generation_prompt


def test_answer_prompt_scope_header_banned_by_default():
    assert "## Scope & Currency" not in _ANSWER_PROMPT
    assert "NO SCOPE/JURISDICTION HEADER BY DEFAULT" in _ANSWER_PROMPT


# ── Fix 2: substantive Direct Answer, no self-contradiction ────────────────────

def test_sections_must_add_new_information():
    assert "ADD NEW information" in final_report_generation_prompt
    assert "DELETE the section" in final_report_generation_prompt
    assert "DELETE this section" in _ANSWER_PROMPT


def test_direct_answer_not_self_contradicting():
    assert "SELF-CONTRADICTION CHECK" in FORMAT_SELF_CHECK_BLOCK
    assert "coherent, honest statement" in FORMAT_SELF_CHECK_BLOCK
    # Pre-flight in the deep-memo prompt and silent self-check in the normal writer.
    assert "SELF-CONTRADICTION" in final_report_generation_prompt
    assert "ONE coherent statement" in _ANSWER_PROMPT


# ── Fix 3: dynamic format selection per query shape ────────────────────────────

def test_query_shape_format_selection_present():
    assert "QUERY-SHAPE FORMAT SELECTION" in RESPONSE_FORMAT_PROMPT_BLOCK
    hard_rule = re.compile(
        r"HARD RULE: a short factual question NEVER earns more than one short\s+paragraph"
    )
    assert hard_rule.search(RESPONSE_FORMAT_PROMPT_BLOCK)
    # The block flows into both writer prompts.
    assert "QUERY-SHAPE FORMAT SELECTION" in _ANSWER_PROMPT
    assert "QUERY-SHAPE FORMAT SELECTION" in final_report_generation_prompt


def test_response_length_proportional_to_query():
    assert "short factual question" in FORMAT_SELF_CHECK_BLOCK
    # MODE 1 prompt mirrors the shape rule.
    assert "Shape follows the question" in _MODE1_ANSWER_PROMPT


# ── Fix 4: staleness flagging for current-status queries ───────────────────────

def test_stale_current_status_flagged():
    assert "STALENESS CHECK" in research_agent_prompt
    assert "more than 6 months older" in research_agent_prompt
    # Writers carry a condensed version of the rule.
    assert "6 months older" in _ANSWER_PROMPT
    assert "6 months older" in final_report_generation_prompt


def test_staleness_points_to_specific_sources():
    assert "cause list" in research_agent_prompt
    assert "cause list" in _ANSWER_PROMPT


# ── Fix 5: internal QA commentary banned in prompts ────────────────────────────

def test_answer_prompt_bans_confidence_commentary():
    assert "Answer Verification Notes" in _ANSWER_PROMPT  # named as forbidden
    assert "self-referential confidence commentary" in _ANSWER_PROMPT
    assert "Confidence gap" in final_report_generation_prompt  # ABSOLUTE BAN clause


def test_log_normal_caveats_never_produces_user_text():
    """The old _append_normal_caveats returned content + QA block; the logger
    replacement must return None and leave nothing to concatenate."""
    det = {
        "passed": False,
        "fabricated": ["(2019) 5 SCC 123"],
        "hedged_despite_sources": True,
        "fetched_count": 2,
    }
    assert _log_normal_caveats(det) is None


# ── Fix 6: cases cannot establish rates/thresholds ─────────────────────────────

def test_no_case_cited_for_stamp_duty_rate():
    assert "AUTHORITY-TYPE MATCH" in CITATION_SCOPE_BLOCK
    assert "Stamp duty RATES" in CITATION_SCOPE_BLOCK
    assert "FDI CAPS" in CITATION_SCOPE_BLOCK
    # The block flows into both writer prompts.
    assert "AUTHORITY-TYPE MATCH" in _ANSWER_PROMPT
    assert "AUTHORITY-TYPE MATCH" in final_report_generation_prompt


def test_researcher_fetches_notification_for_rate_queries():
    assert "FETCH THE NOTIFICATION, NOT CASE LAW" in research_agent_prompt
