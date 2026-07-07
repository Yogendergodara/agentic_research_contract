"""Tests for P2 (court-level single source of truth) and P4 (commencement status)."""

from __future__ import annotations

from deep_research_from_scratch.source_registry import RetrievedSource
from deep_research_from_scratch.validation.commencement import (
    annotate_commencement_status,
    check_commencement_claims,
    extract_source_commencement_date,
)
from deep_research_from_scratch.validation.court_consistency import (
    annotate_court_levels,
    court_level_by_index,
    detect_court_contradictions,
    embedded_higher_authorities,
)


def _allahabad_hc_source() -> RetrievedSource:
    return RetrievedSource(
        url="https://indiankanoon.org/doc/555/",
        title="Jai Prakash Gupta v. State Of U.P. on 12 March, 2018",
        citation="AIR 2018 All 56",
        excerpt=(
            "The Allahabad High Court considered whether parallel proceedings may "
            "continue. It relied on the Supreme Court ruling in M.S. Sheriff v. "
            "State of Madras, AIR 1954 SC 397, holding that the criminal matter "
            "should ordinarily proceed first."
        ),
        fetched=True,
        source_type="indiankanoon",
        authority_tier="primary",
    )


def _sc_source() -> RetrievedSource:
    return RetrievedSource(
        url="https://indiankanoon.org/doc/999/",
        title="Vishaka v. State of Rajasthan on 13 August, 1997",
        citation="AIR 1997 SC 3011",
        excerpt="The Supreme Court laid down guidelines.",
        fetched=True,
        source_type="indiankanoon",
        authority_tier="primary",
    )


# ── P2: court level ───────────────────────────────────────────────────────────


def test_court_level_by_index_derives_from_metadata():
    sources = [_sc_source(), _allahabad_hc_source()]
    mapping = court_level_by_index(sources)
    assert mapping[1] == "Supreme Court"
    assert mapping[2] == "High Court"


def test_detect_contradiction_hc_case_under_sc_heading():
    """The confirmed Jai Prakash Gupta bug: HC case under a Supreme Court heading."""
    sources = [_allahabad_hc_source()]
    report = (
        "## Supreme Court Precedents\n\n"
        "- Jai Prakash Gupta v. State of U.P. [Indian Kanoon:1] held that the "
        "criminal case proceeds first.\n"
    )
    contradictions = detect_court_contradictions(report, sources)
    assert contradictions
    assert contradictions[0].stated_court == "Supreme Court"
    assert contradictions[0].derived_court == "High Court"


def test_annotate_court_levels_appends_correction():
    sources = [_allahabad_hc_source()]
    report = (
        "## Supreme Court Precedents\n\n"
        "- Jai Prakash Gupta v. State of U.P. [Indian Kanoon:1] held X.\n"
    )
    out = annotate_court_levels(report, sources)
    assert "[Court level per source record: High Court]" in out


def test_annotate_court_levels_no_false_positive_when_consistent():
    sources = [_sc_source()]
    report = (
        "## Supreme Court Precedents\n\n"
        "- Vishaka v. State of Rajasthan [Indian Kanoon:1] laid down guidelines.\n"
    )
    out = annotate_court_levels(report, sources)
    assert "Court level per source record" not in out


def test_embedded_supreme_court_authority_surfaced():
    """M.S. Sheriff's SC citation is embedded in the Allahabad HC excerpt."""
    sources = [_allahabad_hc_source()]
    embedded = embedded_higher_authorities(sources)
    assert any("1954 SC 397".upper() in c.upper() for c in embedded)


# ── P4: commencement status ───────────────────────────────────────────────────


def _dpdp_source() -> RetrievedSource:
    return RetrievedSource(
        url="https://www.indiacode.nic.in/handle/123/dpdp",
        title="Digital Personal Data Protection Act, 2023",
        citation=None,
        excerpt=(
            "An Act to provide for the processing of digital personal data. "
            "The provisions shall come into force on such date as the Central "
            "Government may by notification appoint."
        ),
        fetched=True,
        source_type="indiacode",
        authority_tier="primary",
    )


def test_commencement_flags_active_enforcement_of_phased_act():
    sources = [_dpdp_source()]
    report = (
        "## Current Legal Position\n\n"
        "The Data Protection Board is operational as of August 2024 and DPDP Act "
        "penalties are actively being imposed on non-compliant companies.\n"
    )
    findings = check_commencement_claims(report, sources)
    assert findings
    assert any("Digital Personal Data Protection Act" in f.statute for f in findings)


def test_annotate_commencement_appends_marker():
    sources = [_dpdp_source()]
    report = (
        "## Current Legal Position\n\n"
        "DPDP Act penalties are actively being imposed on companies.\n"
    )
    out = annotate_commencement_status(report, sources)
    assert "[COMMENCEMENT UNVERIFIED" in out


def test_commencement_does_not_flag_in_force_bns():
    """BNS is in force from 1 July 2024 — a present-tense claim is fine."""
    sources = [
        RetrievedSource(
            url="https://www.indiacode.nic.in/handle/123/bns",
            title="Bharatiya Nyaya Sanhita, 2023",
            excerpt="This Sanhita shall come into force on 1 July 2024.",
            fetched=True,
            source_type="indiacode",
            authority_tier="primary",
        )
    ]
    report = "The Bharatiya Nyaya Sanhita is now in force for offences after July 2024.\n"
    findings = check_commencement_claims(report, sources)
    assert not findings


def test_commencement_no_claim_no_flag():
    sources = [_dpdp_source()]
    report = "The DPDP Act 2023 establishes a consent framework for data processing.\n"
    assert not check_commencement_claims(report, sources)


def _dpdp_source_with_date() -> RetrievedSource:
    return RetrievedSource(
        url="https://www.indiacode.nic.in/handle/123/dpdp",
        title="Digital Personal Data Protection Act, 2023",
        excerpt=(
            "The Digital Personal Data Protection Rules were notified on "
            "13 November 2025 and shall come into force on the appointed day."
        ),
        fetched=True,
        source_type="indiacode",
        authority_tier="primary",
    )


def test_extract_source_commencement_date_prefers_context_date():
    sources = [_dpdp_source_with_date()]
    aliases = ["dpdp act", "digital personal data protection act", "dpdp rules"]
    found = extract_source_commencement_date(sources, aliases)
    assert found == "13 November 2025"


def test_annotate_includes_verified_date_when_source_has_one():
    sources = [_dpdp_source_with_date()]
    report = "DPDP Act penalties are actively being imposed on companies.\n"
    out = annotate_commencement_status(report, sources)
    assert "[COMMENCEMENT UNVERIFIED" in out
    assert "Last verified against source dated 13 November 2025" in out


def test_annotate_notes_absence_of_source_date():
    sources = [_dpdp_source()]  # excerpt has no concrete date
    report = "DPDP Act penalties are actively being imposed on companies.\n"
    out = annotate_commencement_status(report, sources)
    assert "No commencement date found in retrieved sources" in out


def test_extract_source_date_requires_fetched_source():
    """A snippet-only (unfetched) source must not yield a 'verified' date."""
    snippet = RetrievedSource(
        url="https://www.indiacode.nic.in/handle/123/dpdp",
        title="Digital Personal Data Protection Act, 2023",
        excerpt="Notified on 13 November 2025.",
        fetched=False,
        source_type="indiacode",
        authority_tier="primary",
    )
    aliases = ["dpdp act", "digital personal data protection act"]
    assert extract_source_commencement_date([snippet], aliases) is None
