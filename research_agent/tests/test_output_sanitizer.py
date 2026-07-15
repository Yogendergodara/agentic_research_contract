"""Tests for final output sanitization (Fix 3)."""

import re

from deep_research_from_scratch.output_sanitizer import sanitize_output

METADATA_PATTERNS = [
    "RETRIEVAL_MODE:",
    "TURN_TYPE:",
    "REFRAME BRIEF",
    "FOLLOW-UP BRIEF",
    "PRIOR CONTEXT:",
    "DO NOT REPEAT:",
    "ACTION:",
    "PERSONA REQUESTED:",
]


def test_strips_retrieval_mode_from_heading():
    text = "# RETRIEVAL_MODE: 3 — Full Memo\n\n## Direct Answer\n\nInsurance FDI risks."
    out = sanitize_output(text)
    assert "RETRIEVAL_MODE" not in out
    assert "Insurance FDI risks" in out


def test_strips_turn_type_and_brief_leaks():
    text = (
        "TURN_TYPE: FOLLOW_UP\n"
        "ACTION: Search RBI circular\n"
        "DO NOT REPEAT: prior answer\n\n"
        "The repo rate is 6.5%."
    )
    out = sanitize_output(text)
    for pattern in METADATA_PATTERNS:
        assert pattern not in out
    assert "6.5%" in out


def test_strips_html_entities():
    text = "Section 138 &amp; NI Act &quot;cheque&quot; provisions."
    out = sanitize_output(text)
    assert "&amp;" not in out
    assert "&quot;" not in out
    assert "Section 138" in out


def test_strips_broken_urls_from_prose():
    text = (
        "See https://www.. for details.\n\n"
        "Direct Answer: FDI cap is 74%."
    )
    out = sanitize_output(text)
    assert "https://www.." not in out
    assert "74%" in out


def test_preserves_urls_in_toa_footer():
    text = (
        "Body text with no raw URLs.\n\n"
        "## Table of Authorities\n\n"
        "[Indian Kanoon:1] [Case](https://indiankanoon.org/doc/1/)"
    )
    out = sanitize_output(text)
    assert "https://indiankanoon.org/doc/1/" in out


def test_strips_scraper_metadata():
    text = "Holding text · Primary authority · with citation."
    out = sanitize_output(text)
    assert "Primary authority" not in out


def test_metadata_patterns_absent_for_mode_queries():
    samples = [
        "RETRIEVAL_MODE: 3\n\nAnalyze insurance FDI risks.",
        "RETRIEVAL_MODE: 2\n\nSection 138 NI Act.",
        "Plain prose about consideration.",
    ]
    for sample in samples:
        out = sanitize_output(sample)
        for pattern in METADATA_PATTERNS:
            assert pattern not in out


def test_no_broken_url_pattern_in_output():
    text = "Risk memo cites https://indiacode.nic.in.. and continues."
    out = sanitize_output(text)
    assert not re.search(r"https?://[a-zA-Z0-9.-]+\.\.", out)


def test_preserves_linkified_citations_in_table_body():
    """linkify_citations → sanitize_output must not gut markdown link URLs in tables."""
    text = (
        "## Key Authorities\n\n"
        "| Case | Citation | Principle |\n"
        "| --- | --- | --- |\n"
        "| *Union of India v. Anglo Afghan* | "
        "[eSCR:4](https://digiscr.sci.gov.in/doc/12345/) | "
        "Promissory estoppel against government |\n"
        "| *Indian Contract Act* | "
        "[India Code:2](https://www.indiacode.nic.in/show-data?act=187209) | "
        "Defines consideration |\n"
    )
    out = sanitize_output(text)
    assert "[eSCR:4](https://digiscr.sci.gov.in/doc/12345/)" in out
    assert "[India Code:2](https://www.indiacode.nic.in/show-data?act=187209)" in out
    assert "[eSCR:4](https://)" not in out
    assert "[India Code:2](https://www.)" not in out


def test_still_strips_bare_urls_in_prose():
    text = (
        "See also https://indiankanoon.org/doc/999/ for background.\n\n"
        "Inline cite [Indian Kanoon:1](https://indiankanoon.org/doc/1/) here."
    )
    out = sanitize_output(text)
    assert "https://indiankanoon.org/doc/999/" not in out
    assert "[Indian Kanoon:1](https://indiankanoon.org/doc/1/)" in out


# ── Internal QA/self-review commentary must never reach users ──────────────────

INTERNAL_QA_FORBIDDEN = [
    "Answer Verification Notes",
    "Confidence gap",
    "uncertainty language used despite",
    "Review the cited sources directly to form a definitive conclusion",
]

_CONFIDENCE_GAP_BLOCK = (
    "---\n\n"
    "**Answer Verification Notes**\n\n"
    "> - **Confidence gap**: uncertainty language used despite 2 fetched "
    "primary source(s). Review the cited sources directly to form a definitive "
    "conclusion rather than relying on the hedged language above."
)

_UNVERIFIED_CITATIONS_BLOCK = (
    "---\n\n"
    "**Answer Verification Notes**\n\n"
    "> - **Unverified reporter citations** (present in answer but absent from all "
    "retrieved sources — may be hallucinated): (2019) 5 SCC 123"
)


def test_internal_qa_confidence_gap_block_stripped():
    text = (
        "The FPI limit is governed by SEBI's FPI Regulations 2019 [SEBI:1].\n\n"
        + _CONFIDENCE_GAP_BLOCK
    )
    out = sanitize_output(text)
    for term in INTERNAL_QA_FORBIDDEN:
        assert term not in out, f"Internal QA commentary leaked: {term!r}"
    assert "FPI Regulations 2019" in out


def test_internal_qa_unverified_citations_block_stripped():
    text = (
        "Anticipatory bail is governed by BNSS Section 482 [India Code:1].\n\n"
        + _UNVERIFIED_CITATIONS_BLOCK
    )
    out = sanitize_output(text)
    assert "Answer Verification Notes" not in out
    assert "may be hallucinated" not in out
    assert "BNSS Section 482" in out


def test_internal_qa_combined_block_stripped_preserving_body_and_sources():
    text = (
        "Stamp duty in Maharashtra is set by state notification [eGazette:1].\n\n"
        "## Sources\n\n"
        "[eGazette:1] [Maharashtra Stamp Act notification](https://egazette.mahaonline.gov.in/doc/1)\n\n"
        "---\n\n"
        "**Answer Verification Notes**\n\n"
        "> - **Unverified reporter citations** (present in answer but absent from all "
        "retrieved sources — may be hallucinated): (2020) 3 Bom CR 45\n"
        "> - **Confidence gap**: uncertainty language used despite 3 fetched "
        "primary source(s). Review the cited sources directly to form a definitive "
        "conclusion rather than relying on the hedged language above."
    )
    out = sanitize_output(text)
    for term in INTERNAL_QA_FORBIDDEN:
        assert term not in out, f"Internal QA commentary leaked: {term!r}"
    assert "Stamp duty in Maharashtra" in out
    assert "https://egazette.mahaonline.gov.in/doc/1" in out


# ── Retrieval-budget / redaction artifacts must never reach users ──────────────

def test_retrieval_budget_bracket_artifact_stripped():
    text = (
        "The Amendment Act came into effect by notified commencement. "
        "[Redacted. Only source registry provided. Hard limit reached without "
        "additional fetched content.] Verify citations independently."
    )
    out = sanitize_output(text)
    assert "Redacted" not in out
    assert "Hard limit reached" not in out
    assert "Only source registry provided" not in out
    assert "notified commencement" in out
    assert "Verify citations independently" in out


def test_retrieval_budget_bare_line_stripped():
    text = (
        "Section 9 covers children's data.\n"
        "Hard limit reached without additional fetched content.\n"
        "Consult a qualified Indian lawyer."
    )
    out = sanitize_output(text)
    assert "Hard limit reached" not in out
    assert "children's data" in out
    assert "qualified Indian lawyer" in out


def test_date_shaped_notification_number_flagged():
    text = "The 5% rate applies as per notification No. 2024-05-15 issued by the state."
    out = sanitize_output(text)
    assert "[Verify this circular number]" in out


def test_serial_notification_number_not_flagged():
    text = "The rate was revised by Notification No. 20/2024 under the Stamp Act."
    out = sanitize_output(text)
    assert "[Verify this circular number]" not in out


def test_internal_qa_stray_line_stripped():
    """Even without the block heading, line-level confidence commentary is removed."""
    text = (
        "The Act is fully in force since 1 July 2024.\n"
        "Confidence gap: uncertainty language used despite 4 fetched primary sources.\n"
        "Consult the eGazette for the commencement notification."
    )
    out = sanitize_output(text)
    assert "Confidence gap" not in out
    assert "uncertainty language used despite" not in out
    assert "fully in force" in out
    assert "eGazette" in out
