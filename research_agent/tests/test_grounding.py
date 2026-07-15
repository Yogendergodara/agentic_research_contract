"""Tests for ratio grounding, delivery gate, and domain relevance."""

from __future__ import annotations

from deep_research_from_scratch.source_registry import RetrievedSource
from deep_research_from_scratch.validation.domain_relevance import (
    filter_domain_irrelevant_sources,
)
from deep_research_from_scratch.validation.grounding import (
    apply_delivery_grounding_gate,
    build_cited_authorities_section,
    cited_source_indices,
    detect_truncation,
    fix_leaked_database_citations,
    redact_out_of_range_citations,
    strip_ungrounded_case_blocks,
    verify_ratio_grounding,
)


def _workmen_source() -> RetrievedSource:
    return RetrievedSource(
        url="https://indiankanoon.org/doc/123/",
        title="Workmen v. Balmer Lawrie & Co.",
        citation="1964 SCR (5) 344",
        excerpt=(
            "This appeal concerns the retirement age of workmen employed by the respondent. "
            "The dispute relates to industrial employment and retrenchment compensation."
        ),
        fetched=True,
        source_type="indiankanoon",
        authority_tier="primary",
    )


def test_ratio_grounding_flags_fabricated_veil_piercing_quote():
    """Known hallucination: corporate veil quote on an industrial dispute case."""
    sources = [_workmen_source()]
    report = (
        "## Key Authorities\n\n"
        "[Workmen v. Balmer Lawrie](https://indiankanoon.org/doc/123/) [Indian Kanoon:1]\n"
        '  Ratio: "There may be cases where the corporate entity is to be ignored and the veil lifted."\n\n'
        "## Analysis\n\n"
        "Courts may pierce the veil [Indian Kanoon:1].\n\n"
        "## Current Legal Position\n\nSettled.\n\n"
        "## Next Steps\n\n1. Review records.\n\n"
        "## Suggested Follow-up Queries\n\n1. What factors apply?\n\n"
        "*This is AI-assisted legal research; consult a lawyer for advice.*"
    )
    ungrounded = verify_ratio_grounding(report, sources)
    assert ungrounded, "Fabricated veil-piercing ratio should fail grounding"

    gated, issues = apply_delivery_grounding_gate(report, sources)
    assert issues.ungrounded_ratios
    assert "[RATIO NOT SUPPORTED BY RETRIEVED TEXT]" in gated
    assert "corporate entity is to be ignored" not in gated


def test_p0_no_ratio_survives_for_removed_citation():
    """P0: a case with no retrieved source must not carry a generated ratio block."""
    # Only ONE source is retrieved. The report cites a DIFFERENT, unretrieved case
    # (the confirmed real failure) with a confident fabricated ratio + key holding.
    sources = [_workmen_source()]
    report = (
        "## Key Authorities\n\n"
        "- Superintendence Company of India v. Krishan Murgai [Indian Kanoon:2]\n"
        '  Ratio: "A post-service non-compete covenant is enforceable where reasonable in scope."\n'
        '  Key holding: "The Supreme Court upheld the restraint as a valid protection of trade secrets."\n\n'
        "- Niranjan Shankar Golikari v. Century Spinning [Indian Kanoon:3]\n"
        "  Key holding: The negative covenant operating during employment was enforced by the Court.\n\n"
        "## Analysis\n\n"
        "Restraints are assessed for reasonableness.\n\n"
        "## Current Legal Position\n\nSettled.\n\n"
        "## Next Steps\n\n1. Review the employment contract.\n\n"
        "## Suggested Follow-up Queries\n\n1. What is the per-se-void standard?\n\n"
        "*This is AI-assisted legal research; consult a lawyer for advice.*"
    )

    gated, _issues = apply_delivery_grounding_gate(
        report, sources, findings=sources[0].excerpt
    )

    # The unretrieved case names and their fabricated holdings must be gone.
    assert "Krishan Murgai" not in gated
    assert "Niranjan Shankar Golikari" not in gated
    assert "non-compete covenant is enforceable" not in gated
    assert "valid protection of trade secrets" not in gated
    assert "negative covenant operating during employment" not in gated
    # No orphaned ratio/holding field lines should remain anywhere in the body.
    for line in gated.splitlines():
        stripped = line.strip().lower()
        assert not stripped.startswith("ratio:")
        assert not stripped.startswith("key holding:")


def test_p0_simulate_source_dropped_mid_pipeline():
    """CI guard: remove a source document mid-pipeline; assert no ratio is emitted.

    Mirrors the required build-time test in the spec: deliberately drop the source
    backing one citation, then assert the final answer contains NO generated ratio
    text for it.
    """
    full_sources = [
        _workmen_source(),
        RetrievedSource(
            url="https://indiankanoon.org/doc/777/",
            title="Management of Willcox Buckwell (India) Ltd. v. Jagannath",
            citation="AIR 1965 SC 100",
            excerpt="Industrial dispute regarding dismissal and domestic enquiry.",
            fetched=True,
            source_type="indiankanoon",
            authority_tier="primary",
        ),
    ]
    report = (
        "## Key Authorities\n\n"
        "- Management of Willcox Buckwell (India) Ltd. v. Jagannath [Indian Kanoon:2]\n"
        '  Ratio: "The Supreme Court held that termination without a domestic enquiry is per se void."\n\n'
        "## Analysis\n\nEnquiry requirements apply.\n\n"
        "## Current Legal Position\n\nSettled.\n\n"
        "## Next Steps\n\n1. Check enquiry records.\n\n"
        "## Suggested Follow-up Queries\n\n1. What enquiry steps are mandatory?\n\n"
        "*This is AI-assisted legal research; consult a lawyer for advice.*"
    )

    # Drop the Willcox source mid-pipeline (simulate retrieval failure for it).
    degraded_sources = [full_sources[0]]

    gated, _issues = apply_delivery_grounding_gate(
        report, degraded_sources, findings=degraded_sources[0].excerpt
    )

    assert "Willcox Buckwell" not in gated
    assert "termination without a domestic enquiry is per se void" not in gated
    for line in gated.splitlines():
        assert not line.strip().lower().startswith("ratio:")


def test_strip_ungrounded_case_blocks_keeps_grounded_entries():
    """Block stripper must not remove entries that have a real source."""
    report = (
        "## Key Authorities\n\n"
        "- Real Case v. State [Indian Kanoon:1]\n"
        '  Ratio: "The court allowed the appeal."\n'
        "- Fake Case v. Nobody [CITATION REMOVED — not in retrieved sources]\n"
        '  Ratio: "Fabricated holding text here."\n\n'
        "## Analysis\n\nText.\n"
    )
    out = strip_ungrounded_case_blocks(report)
    assert "Real Case v. State" in out
    assert "The court allowed the appeal" in out
    assert "Fake Case v. Nobody" not in out
    assert "Fabricated holding text here" not in out


def test_delivery_gate_redacts_fabricated_reporter_citation():
    sources = [_workmen_source()]
    report = (
        "## Direct Answer\n\n"
        "The law is clear per Workmen v. Balmer Lawrie, 1964 SCR (5) 344 [Indian Kanoon:1].\n\n"
        "## Current Legal Position\n\nSettled.\n\n"
        "## Next Steps\n\n1. Step.\n\n"
        "## Suggested Follow-up Queries\n\n1. Q?\n\n"
        "*This is AI-assisted legal research; consult a lawyer for advice.*"
    )
    gated, issues = apply_delivery_grounding_gate(
        report,
        sources,
        findings=sources[0].excerpt,
        fabricated=["1964 SCR (5) 344"],
    )
    assert "1964 SCR (5) 344" not in gated or "[CITATION REMOVED" in gated


def test_table_of_authorities_only_lists_cited_sources():
    sources = [
        _workmen_source(),
        RetrievedSource(
            url="https://indiankanoon.org/doc/999/",
            title="Unused Case",
            excerpt="Never cited.",
            fetched=True,
            source_type="indiankanoon",
        ),
    ]
    report = (
        "## Analysis\n\n"
        "Industrial dispute principles apply [Indian Kanoon:1].\n\n"
        "## Current Legal Position\n\nSettled.\n\n"
        "## Next Steps\n\n1. Step.\n\n"
        "## Suggested Follow-up Queries\n\n1. Q?\n\n"
        "*This is AI-assisted legal research; consult a lawyer for advice.*"
    )
    out = build_cited_authorities_section(report, sources)
    assert "Unused Case" not in out
    assert "Workmen" in out
    assert cited_source_indices(report) == {1}


def test_domain_filter_drops_bns_from_fintech_query():
    brief = "PE investment risk assessment under FEMA and RBI fintech regulation"
    sources = [
        RetrievedSource(
            url="https://indiacode.nic.in/bns/",
            title="Bharatiya Nyaya Sanhita, 2023",
            excerpt="General provisions code.",
            fetched=True,
            source_type="indiacode",
        ),
        RetrievedSource(
            url="https://indiacode.nic.in/fema/",
            title="Foreign Exchange Management Act",
            excerpt="Regulation of foreign investment.",
            fetched=True,
            source_type="indiacode",
        ),
    ]
    clean, dropped = filter_domain_irrelevant_sources(sources, brief)
    assert dropped == 1
    assert all("Nyaya" not in s.title for s in clean)
    assert any("Foreign Exchange" in s.title for s in clean)


def test_fix_leaked_database_citation_in_prose():
    text = "Non-compliance risks enforcement action Indian Kanoon."
    fixed = fix_leaked_database_citations(text)
    assert "Indian Kanoon" not in fixed
    assert "enforcement action" in fixed


def test_detect_truncation_mid_sentence():
    truncated = (
        "## Analysis\n\n"
        "The RBI may act under Section 13\n\n"
        "## Current Legal Position\n\nMissing.\n"
    )
    assert detect_truncation(truncated) is True

    complete = (
        "## Analysis\n\n"
        "The RBI may act under Section 13 of FEMA [India Code:1].\n\n"
        "## Current Legal Position\n\nSettled.\n\n"
        "## Next Steps\n\n1. Step.\n\n"
        "## Suggested Follow-up Queries\n\n1. Q?\n\n"
        "*This is AI-assisted legal research; consult a lawyer for advice.*"
    )
    assert detect_truncation(complete) is False
