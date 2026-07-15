"""Tests for memorandum source post-processing."""

from deep_research_from_scratch.output_sanitizer import sanitize_output
from deep_research_from_scratch.report_sources import (
    build_case_digest,
    ensure_sources_section,
    format_key_authorities,
    linkify_citations,
    strip_status_tags,
)
from deep_research_from_scratch.research_agent_normal import (
    _append_sources_section,
    _missing_normal_sections,
)
from deep_research_from_scratch.source_registry import RetrievedSource


def _sample_source() -> RetrievedSource:
    return RetrievedSource(
        url="https://indiankanoon.org/doc/999/",
        title="Alpha v Beta",
        fetched=True,
        source_type="indiankanoon",
    )


def test_build_case_digest_includes_full_urls():
    sources = [
        RetrievedSource(
            url="https://indiankanoon.org/doc/123456/",
            title="Test v State",
            fetched=True,
            excerpt="The court held that indefinite freeze is impermissible.",
        )
    ]
    digest = build_case_digest(sources)
    assert "https://indiankanoon.org/doc/123456/" in digest
    assert "indefinite freeze" in digest


def test_ensure_sources_section_appends_full_urls():
    report = "## Discussion\nSome analysis [Indian Kanoon:1].\n\n## Disclaimer\nNot legal advice."
    sources = [_sample_source()]
    out = ensure_sources_section(report, sources)
    assert "### Sources" in out
    assert "[Indian Kanoon:1] [Alpha v Beta](https://indiankanoon.org/doc/999/)" in out


def test_ensure_sources_section_strips_table_of_authorities():
    report = (
        "## Discussion\nHolding [Indian Kanoon:1].\n\n"
        "## Table of Authorities\n\n"
        "[Indian Kanoon:1] Alpha v Beta — stale footer\n\n"
        "## Disclaimer\nNot legal advice."
    )
    out = ensure_sources_section(report, [_sample_source()])
    assert "stale footer" not in out
    assert "## Table of Authorities" in out
    assert "[Indian Kanoon:1] [Alpha v Beta](https://indiankanoon.org/doc/999/)" in out


def test_deep_finalize_sequence_linkifies_inline_tokens():
    report = "## Discussion\nThe court held X [Indian Kanoon:1]."
    sources = [_sample_source()]
    out = linkify_citations(ensure_sources_section(report, sources), sources)
    assert "[Indian Kanoon:1](https://indiankanoon.org/doc/999/" in out
    assert "<a href" not in out
    assert "## Table of Authorities" in out


def test_normal_post_processing_linkifies_body_and_footer():
    report = "## Brief Answer\nSection 103 applies [Indian Kanoon:1]."
    sources = [_sample_source()]
    out = linkify_citations(_append_sources_section(report, sources), sources)
    assert "[Indian Kanoon:1](https://indiankanoon.org/doc/999/" in out
    assert "<a href" not in out
    # Single cited source → compact footer, not a full Table of Authorities
    assert "### Sources" in out
    assert "## Table of Authorities" not in out


def test_linkify_then_sanitize_preserves_inline_citation_urls():
    """Regression: final sanitize_output must not break linkified citations."""
    report = (
        "## Brief Answer\n"
        "Holding [eSCR:1] and statute [India Code:2].\n\n"
        "## Table of Authorities\n\n"
        "**Case Law**\n"
        "[eSCR:1] [Alpha v Beta](https://digiscr.sci.gov.in/doc/1/)\n"
    )
    sources = [
        RetrievedSource(
            url="https://digiscr.sci.gov.in/doc/1/",
            title="Alpha v Beta",
            fetched=True,
            source_type="escr",
        ),
        RetrievedSource(
            url="https://www.indiacode.nic.in/show-data?act=187209",
            title="Indian Contract Act",
            fetched=True,
            source_type="indiacode",
        ),
    ]
    linkified = linkify_citations(report, sources)
    out = sanitize_output(linkified)
    assert "[eSCR:1](https://digiscr.sci.gov.in/doc/1/)" in out
    assert "[eSCR:1](https://)" not in out


def test_strip_status_tags_removes_verified_and_legacy_fetched():
    text = (
        "## Key Authorities\n\n"
        "[Indian Kanoon:1] [VERIFIED] — Alpha v Beta\n"
        "Footer  [fetched] and [snippet only]\n"
    )
    out = strip_status_tags(text)
    assert "[VERIFIED]" not in out
    assert "[fetched]" not in out
    assert "[snippet only]" not in out.lower()
    assert "[Indian Kanoon:1]" in out


def test_format_key_authorities_rewrites_with_descriptive_links():
    report = (
        "## Key Authorities\n\n"
        "[Indian Kanoon:1] [VERIFIED] — Alpha v Beta, 2021 SCC 1\n"
        "  Ratio: \"holding text\"\n\n"
        "## Key Points\n\n"
        "- Point one [Indian Kanoon:1]."
    )
    sources = [_sample_source()]
    out = format_key_authorities(strip_status_tags(report), sources)
    assert "[Alpha v Beta](https://indiankanoon.org/doc/999/" in out
    assert "[Indian Kanoon:1]" in out


def test_format_key_authorities_drops_foreign_entries():
    report = (
        "## Key Authorities\n\n"
        "[web:1] [SNIPPET] — American Cyanamid Co. v. Ethicon Ltd., [1975] UKHL 1\n\n"
        "[Indian Kanoon:2] — Alpha v Beta\n"
    )
    sources = [
        RetrievedSource(
            url="https://example.com/uk/",
            title="American Cyanamid",
            fetched=False,
            source_type="web",
        ),
        _sample_source(),
    ]
    out = format_key_authorities(report, sources)
    assert "American Cyanamid" not in out
    assert "Alpha v Beta" in out


def test_missing_normal_sections_detects_tail_gaps():
    complete = (
        "## Current Legal Position\nSettled.\n\n"
        "## Next Steps\n1. Do X\n\n"
        "## Suggested Follow-up Queries\n1. Q?\n\n"
        "*This is AI-assisted legal research; consult a lawyer for advice.*"
    )
    assert _missing_normal_sections(complete) == []

    partial = "## Analysis\nSome text."
    missing = _missing_normal_sections(partial)
    assert "Current Legal Position" in missing
    assert "Next Steps" in missing
    assert "Suggested Follow-up Queries" in missing
    assert "Disclaimer" in missing
