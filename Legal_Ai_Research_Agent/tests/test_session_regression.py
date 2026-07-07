"""Combined session regression tests for ToA isolation, metadata, and regulatory routing."""

from deep_research_from_scratch.output_sanitizer import sanitize_output
from deep_research_from_scratch.research_agent_normal import (
    _append_sources_section,
    _collect_turn_sources,
    _is_universal_toa_exclusion,
)
from deep_research_from_scratch.research_agent_scope import _is_regulatory_in_scope
from deep_research_from_scratch.retrieval_mode import resolve_retrieval_mode
from deep_research_from_scratch.source_registry import RetrievedSource


def _src(url: str, title: str = "Source", source_type: str = "web") -> RetrievedSource:
    return RetrievedSource(
        url=url,
        title=title,
        source_type=source_type,
        fetched=True,
        authority_tier="primary",
    )


def test_session_turn_isolation_simulation():
    """Five-query session: turn 2 ToA must not include turn 1 sources."""
    turn1_sources = [
        _src("https://en.wikipedia.org/wiki/Supreme_Court_of_India", "SC Wikipedia"),
        _src("https://main.sci.gov.in/contact-us", "Contact Us"),
    ]
    turn2_sources = [
        _src("https://indiankanoon.org/doc/ni138/", "NI Act Case", "indiankanoon"),
    ]

    state_after_turn1 = {
        "retrieved_sources": turn1_sources,
        "turn_retrieved_sources": turn1_sources,
    }
    state_after_turn2_brief = {
        **state_after_turn1,
        "retrieved_sources": turn1_sources + turn2_sources,
        "turn_retrieved_sources": [],
        "turn_notes": "",
    }
    state_after_turn2_search = {
        **state_after_turn2_brief,
        "turn_retrieved_sources": turn2_sources,
        "turn_notes": "[Search] NI Act results",
    }

    assert len(_collect_turn_sources(state_after_turn1)) == 2
    assert len(_collect_turn_sources(state_after_turn2_brief)) == 0
    assert len(_collect_turn_sources(state_after_turn2_search)) == 1

    body = "Section 138 applies [Indian Kanoon:1]."
    toa = _append_sources_section(body, _collect_turn_sources(state_after_turn2_search))
    assert "indiankanoon.org/doc/ni138" in toa
    assert "wikipedia" not in toa.lower()
    assert "contact-us" not in toa.lower()


def test_metadata_stripped_from_mode3_output():
    raw = (
        "RETRIEVAL_MODE: 3\n"
        "TURN_TYPE: NEW_RESEARCH\n"
        "PRIOR CONTEXT: insurance FDI\n"
        "INSTRUCTION: write memo\n\n"
        "## Direct Answer\n\nInsurance FDI cap is 74%."
    )
    out = sanitize_output(raw)
    for leak in ("RETRIEVAL_MODE", "TURN_TYPE", "PRIOR CONTEXT", "INSTRUCTION"):
        assert leak not in out
    assert "74%" in out


def test_crr_not_out_of_scope():
    query = "What is the current repo rate?"
    assert _is_regulatory_in_scope(query)
    brief = f"RETRIEVAL_MODE: 2\nResearch current RBI repo rate for {query}"
    assert resolve_retrieval_mode(brief, query) == 2


def test_consideration_mode1_no_toa():
    body = "Consideration is the price paid for a promise in a contract."
    sources = [_src("https://indiankanoon.org/doc/contract/", "Contract Act", "indiankanoon")]
    out = _append_sources_section(body, sources)
    assert "## Table of Authorities" not in out


def test_universal_exclusions_after_sc_query():
    wiki = _src("https://en.wikipedia.org/wiki/Supreme_Court_of_India", "Wikipedia")
    assert _is_universal_toa_exclusion(wiki)
    body = "The court sits in New Delhi [Web:1]."
    out = _append_sources_section(body, [wiki])
    assert "## Table of Authorities" not in out
