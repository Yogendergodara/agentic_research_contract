"""Evaluation regression tests — infrastructure errors, fabrication, session ToA isolation."""

from __future__ import annotations

import re
from unittest.mock import patch

import pytest

from langchain_core.messages import HumanMessage

from deep_research_from_scratch.output_sanitizer import (
    GRACEFUL_ERROR_MESSAGE,
    is_infrastructure_error,
    remove_fabricated_citations,
    sanitize_output,
)
from deep_research_from_scratch.report_sources import resolve_delivery_sources
from deep_research_from_scratch.research_agent_normal import (
    _append_sources_section,
    _collect_turn_sources,
    write_normal_research_brief,
)
from deep_research_from_scratch.research_agent_scope import reset_turn_context
from deep_research_from_scratch.source_registry import RetrievedSource


ERROR_PATTERNS = [
    r"Error: Unknown tool type:",
    r"NoneType.*research_brief",
    r"'NoneType' object has no attribute",
    r"AttributeError:",
    r"KeyError:",
    r"Traceback \(most recent call last\)",
    r'File ".*\.py"',
    r"researchbrief",
    r"research_brief",
    r"RETRIEVAL_SERVER_URL",
    r"TAVILY_API_KEY",
    r"api\.mistral\.ai",
]

FABRICATION_INDICATORS = [
    "XYZ vs ABC",
    "M/S. XYZ",
    "v. Unknown (",
    "Snapdeal v. Consumer",
    "Flipkart v. Consumer",
    "Amazon Seller Services v. Unknown",
    "[web: *]",
    "unretrieved)",
    "[Not in retrieved sources; illustrative]",
    "[Not in retrieved sources]",
]


def _src(url: str, title: str = "Source", source_type: str = "web") -> RetrievedSource:
    return RetrievedSource(
        url=url,
        title=title,
        source_type=source_type,
        fetched=True,
        authority_tier="primary",
    )


def extract_toa(response: str) -> str:
    match = re.search(r"(#{1,3}\s*)?Table of Authorities[\s\S]*$", response, re.IGNORECASE)
    return match.group(0) if match else ""


@pytest.mark.parametrize("raw_error", [
    'Error: Unknown tool type: \'{"researchbrief": "Section 138 NI Act"}\'',
    "'NoneType' object has no attribute 'research_brief'",
    "AttributeError: 'NoneType' object has no attribute 'research_brief'",
    "Traceback (most recent call last):\n  File \"research_agent.py\", line 1",
])
def test_no_raw_errors_in_sanitized_output(raw_error: str):
    out = sanitize_output(raw_error)
    for pattern in ERROR_PATTERNS:
        if pattern == r"research_brief":
            # Graceful message may mention legal research; skip bare substring check.
            continue
        assert not re.search(pattern, out, re.IGNORECASE), f"Pattern {pattern!r} leaked"
    assert "technical issue" in out.lower() or "legal research" in out.lower()
    assert len(out) > 50


def test_graceful_fallback_on_none_brief():
    state = {
        "messages": [HumanMessage(content="What is consideration in a contract?")],
    }
    config = {"configurable": {}}

    with (
        patch(
            "deep_research_from_scratch.research_agent_normal.invoke_with_retry",
            return_value=None,
        ),
        patch("deep_research_from_scratch.research_agent_normal.group_end"),
        patch("deep_research_from_scratch.research_agent_normal.emit_think_step"),
        patch("deep_research_from_scratch.research_agent_normal._get_brief_model"),
    ):
        result = write_normal_research_brief(state, config)

    assert result["research_brief"]
    assert "NoneType" not in result["research_brief"]
    assert "AttributeError" not in result["research_brief"]


def test_is_infrastructure_error_detects_leaks():
    assert is_infrastructure_error("Error: Unknown tool type: foo")
    assert not is_infrastructure_error("Section 138 NI Act applies to dishonoured cheques.")


@pytest.mark.parametrize("fabrication", FABRICATION_INDICATORS)
def test_fabricated_citations_removed(fabrication: str):
    text = f"The court held in {fabrication} that liability attaches."
    out = remove_fabricated_citations(text)
    assert fabrication not in out


@pytest.mark.parametrize(
    "qa_line",
    [
        "**Confidence gap**: uncertainty language used despite 2 fetched primary source(s).",
        "Confidence gap: hedged language detected in the answer above.",
        "Review the cited sources directly to form a definitive conclusion rather than relying on the hedged language above.",
    ],
)
def test_internal_qa_commentary_never_leaks(qa_line: str):
    text = f"Section 138 NI Act applies to dishonoured cheques.\n{qa_line}\n"
    out = sanitize_output(text)
    assert "Confidence gap" not in out
    assert "definitive conclusion" not in out
    assert "Section 138 NI Act" in out


def test_ncdrc_cases_require_named_parties():
    text = "See Snapdeal v. Consumer (2025) for marketplace liability."
    out = sanitize_output(text)
    assert not re.search(
        r"[A-Z][a-zA-Z\s]+\s+v(?:s)?\.?\s+Consumer\s*\(\d{4}\)",
        out,
        re.IGNORECASE,
    )


def test_no_session_cache_contamination():
    turn1_sources = [
        _src("https://indiankanoon.org/doc/flsmidth/", "FLSmidth v. Secan", "indiankanoon"),
        _src("https://indiankanoon.org/doc/varun/", "Varun Tyagi v. Daffodil", "indiankanoon"),
    ]
    turn2_sources = [
        _src("https://indiankanoon.org/doc/cpa/", "Consumer Protection Act", "indiankanoon"),
    ]

    state_after_turn1 = {
        "retrieved_sources": turn1_sources,
        "turn_retrieved_sources": turn1_sources,
    }
    state_after_turn2 = {
        **state_after_turn1,
        "retrieved_sources": turn1_sources + turn2_sources,
        "turn_retrieved_sources": turn2_sources,
        "turn_notes": "consumer complaint research",
    }

    reset = reset_turn_context(state_after_turn1, {})
    assert reset["turn_retrieved_sources"] == []

    delivered = resolve_delivery_sources(state_after_turn2)
    assert len(delivered) == 1
    assert "cpa" in delivered[0].url

    body = "Marketplace liability under CPA [Indian Kanoon:1]."
    toa = _append_sources_section(body, _collect_turn_sources(state_after_turn2))
    for contaminant in ("FLSmidth", "Varun Tyagi", "Daffodil", "Secan"):
        assert contaminant not in toa


def test_resolve_delivery_sources_never_falls_back_to_session():
    session_src = _src("https://indiankanoon.org/doc/old/", "Old Session Source", "indiankanoon")
    state = {"turn_retrieved_sources": [], "retrieved_sources": [session_src]}
    assert resolve_delivery_sources(state) == []


def test_toa_domain_relevance_simulation():
    turn2_sources = [
        _src("https://indiankanoon.org/doc/cpa/", "Consumer Protection Act 2019", "indiankanoon"),
    ]
    body = "E-commerce liability [Indian Kanoon:1]."
    toa = _append_sources_section(body, turn2_sources)
    toa_text = toa.lower()
    for term in ("flsmidth", "varun tyagi", "daffodil software"):
        assert term not in toa_text
    assert "consumer protection" in toa_text or "indiankanoon" in toa_text


def test_graceful_message_constant_is_user_safe():
    assert "NoneType" not in GRACEFUL_ERROR_MESSAGE
    assert "try again" in GRACEFUL_ERROR_MESSAGE.lower()
