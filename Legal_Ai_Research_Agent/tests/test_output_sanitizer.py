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
