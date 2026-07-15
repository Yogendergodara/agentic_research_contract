"""Deep pipeline ToA isolation — body-citation filter and turn-scoped delivery."""

from deep_research_from_scratch.report_sources import (
    ensure_sources_section,
    is_universal_toa_exclusion,
    resolve_delivery_sources,
)
from deep_research_from_scratch.research_agent_full import _delivery_sources
from deep_research_from_scratch.source_registry import RetrievedSource


def _src(url: str, title: str = "Source", source_type: str = "web") -> RetrievedSource:
    return RetrievedSource(
        url=url,
        title=title,
        source_type=source_type,
        fetched=True,
        authority_tier="primary",
    )


def test_deep_ensure_sources_section_body_citation_only():
    turn1 = _src("https://en.wikipedia.org/wiki/Supreme_Court_of_India", "SC Wikipedia")
    turn2 = _src("https://indiankanoon.org/doc/138/", "NI Act", "indiankanoon")
    body = "## Analysis\nSection 138 applies [Indian Kanoon:1]."
    out = ensure_sources_section(body, [turn2])
    assert "indiankanoon.org/doc/138" in out
    assert "wikipedia" not in out.lower()

    stale_out = ensure_sources_section(body, [turn1, turn2])
    assert "wikipedia" not in stale_out.lower()


def test_resolve_delivery_sources_prefers_turn():
    turn_src = _src("https://indiankanoon.org/doc/turn/", "Turn", "indiankanoon")
    session_src = _src("https://indiankanoon.org/doc/old/", "Old", "indiankanoon")
    state = {
        "turn_retrieved_sources": [turn_src],
        "retrieved_sources": [session_src, turn_src],
    }
    delivered = resolve_delivery_sources(state)
    assert len(delivered) == 1
    assert delivered[0].url.endswith("/turn/")

    assert len(_delivery_sources(state)) == 1


def test_deep_omits_toa_without_body_citations():
    sources = [_src("https://indiankanoon.org/doc/1/", "Case", "indiankanoon")]
    report = "## Discussion\nGeneral legal background with no inline citations."
    out = ensure_sources_section(report, sources)
    assert "## Table of Authorities" not in out


def test_deep_universal_exclusion():
    wiki = _src("https://en.wikipedia.org/wiki/SC", "Wikipedia")
    assert is_universal_toa_exclusion(wiki)
    body = "## Analysis\nSee [Web:1]."
    out = ensure_sources_section(body, [wiki])
    assert "## Table of Authorities" not in out


def test_ensure_sources_no_dump_all_on_index_mismatch():
    """Index mismatch must omit ToA rather than listing every fetched source."""
    a = _src("https://example.com/a", "Fetched A")
    b = _src("https://example.com/b", "Fetched B")
    body = "## Analysis\nSee authority [Web:9]."
    out = ensure_sources_section(body, [a, b])
    assert "## Table of Authorities" not in out
    assert "Fetched A" not in out
    assert "Fetched B" not in out
