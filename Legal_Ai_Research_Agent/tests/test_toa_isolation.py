"""Tests for per-turn ToA isolation and body-citation filtering (Fix 1)."""

from deep_research_from_scratch.research_agent_normal import (
    _append_sources_section,
    _cited_source_indices,
    _is_universal_toa_exclusion,
)
from deep_research_from_scratch.source_registry import RetrievedSource


def _src(url: str, title: str = "Source", source_type: str = "web") -> RetrievedSource:
    return RetrievedSource(
        url=url,
        title=title,
        source_type=source_type,
        fetched=True,
        authority_tier="primary",
    )


def test_turn2_toa_excludes_turn1_sources():
    """1.1 — ToA only includes sources cited in the current answer body."""
    turn1 = _src("https://en.wikipedia.org/wiki/Supreme_Court_of_India", "SC Wikipedia")
    turn2_a = _src("https://indiankanoon.org/doc/ni138/", "NI Act", "indiankanoon")
    turn2_b = _src("https://indiacode.nic.in/ni138", "NI Act Statute", "indiacode")

    body = (
        "Section 138 applies to dishonoured cheques [Indian Kanoon:1] "
        "and the statute text confirms [India Code:2]."
    )
    turn2_sources = [turn2_a, turn2_b]

    out = _append_sources_section(body, turn2_sources)

    assert "indiankanoon.org/doc/ni138" in out
    assert "indiacode.nic.in/ni138" in out
    assert "wikipedia" not in out.lower()
    assert turn1.url not in out


def test_toa_count_matches_body_citations():
    """1.2 — ToA row count equals unique body citation indices (after exclusions)."""
    sources = [
        _src("https://indiankanoon.org/doc/1/", "Case A", "indiankanoon"),
        _src("https://indiankanoon.org/doc/2/", "Case B", "indiankanoon"),
        _src("https://lawrato.com/advice", "Lawrato"),
    ]
    body = "Holding from [Indian Kanoon:1] and [Indian Kanoon:2]."

    cited = _cited_source_indices(body)
    assert cited == {1, 2}

    out = _append_sources_section(body, sources)
    assert out.count("indiankanoon.org") == 2
    assert "lawrato" not in out.lower()


def test_universal_toa_exclusion_wikipedia_and_contact():
    """1.3 — universal exclusions never appear even when cited."""
    wiki = _src("https://en.wikipedia.org/wiki/Supreme_Court_of_India", "Wikipedia SC")
    contact = _src("https://main.sci.gov.in/contact-us", "Contact Us")
    assert _is_universal_toa_exclusion(wiki)
    assert _is_universal_toa_exclusion(contact)

    body = "See [Web:1] and [Web:2]."
    out = _append_sources_section(body, [wiki, contact])
    assert "## Table of Authorities" not in out


def test_omit_toa_when_no_body_citations():
    """ToA omitted when answer body has no inline citations."""
    sources = [_src("https://indiankanoon.org/doc/1/", "Case", "indiankanoon")]
    body = "Consideration is an essential element of a valid contract."
    out = _append_sources_section(body, sources)
    assert "## Table of Authorities" not in out
