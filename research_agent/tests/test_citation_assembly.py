"""Unified citation assembly + sticky-contamination scrubbing."""

from __future__ import annotations

from research_agent.citation_assembly import (
    assemble_citations,
    reconcile_citation_indices,
    scrub_domain_mismatched_prose,
)
from research_agent.citation_domain import filter_sources_by_citation_domain
from research_agent.source_registry import RetrievedSource


def _src(i: int, title: str, url: str = "") -> RetrievedSource:
    return RetrievedSource(
        url=url or f"https://indiankanoon.org/doc/{1000 + i}/",
        title=title,
        source_type="indiankanoon",
        authority_tier="primary",
        fetched=True,
        excerpt=f"Holding text for {title}",
    )


class TestScrubDomainMismatchedProse:
    def test_court_fees_scrubbed_from_adjournment_answer(self):
        query = "What are the limits on adjournments in civil trials?"
        text = (
            "Adjournments are limited by procedural rules. "
            "See also the Court-Fees Act and Delhi Court Fee Amendment Act 2012."
        )
        out = scrub_domain_mismatched_prose(query, text)
        assert "court-fees act" not in out.lower() or "citation removed" in out.lower()
        assert "domain mismatch" in out.lower() or "court-fees act" not in out.lower()


class TestReconcileIndices:
    def test_out_of_range_index_removed(self):
        sources = [_src(1, "Case A"), _src(2, "Case B")]
        text = "Held in [Indian Kanoon:1]. Also see [Indian Kanoon:9]."
        out = reconcile_citation_indices(text, sources)
        assert "[Indian Kanoon:1]" in out
        assert "out of range" in out.lower()


class TestAssembleCitations:
    def test_contaminant_source_dropped_from_registry_path(self):
        query = "What are adjournment limits in Indian civil procedure?"
        sources = [
            _src(1, "Adjournment practice directions"),
            _src(
                2,
                "Court-Fees Act and Delhi Court Fee Amendment Act 2012",
                "https://indiacode.nic.in/court-fees",
            ),
        ]
        filtered = filter_sources_by_citation_domain(query, sources)
        assert all("court-fees" not in (s.title or "").lower() for s in filtered)

    def test_assemble_scrubs_sticky_body_and_sanitizes(self):
        query = "Video conferencing for witness testimony in criminal trials"
        sources = [_src(1, "Praful B Desai v State of Maharashtra")]
        body = (
            "Video conferencing is permitted for witness examination. "
            "Also see Court-Fees Act [Indian Kanoon:1].\n"
            "USER_INTENT: explain\nOUTPUT_CONTRACT: default\n"
        )
        out = assemble_citations(
            body,
            sources,
            query=query,
            brief="TOPIC_ISOLATION: Ignore prior topics.",
            retrieval_mode=2,
            conversation_id="test-session",
        )
        assert "USER_INTENT" not in out
        assert "OUTPUT_CONTRACT" not in out
