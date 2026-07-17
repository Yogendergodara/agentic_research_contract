"""Tests for the deterministic citation path + normal-mode temporal guidance."""

from research_agent.citation_path import (
    ACT_FULL_NAMES,
    build_citation_path_queries,
)
from research_agent.query_routing import parse_statute_reference
from research_agent.temporal.law_selector import (
    DUAL_ERA_NOTE,
    format_law_guidance,
    select_applicable_law,
)


# ── parse_statute_reference extensions ──────────────────────────────────────────


def test_parse_ni_act_abbreviation():
    ref = parse_statute_reference("What is Section 138 of the NI Act?")
    assert ref is not None
    assert ref["statute"] == "ni_act"
    assert ref["section"] == "138"
    assert ref["provision"] == "section"


def test_parse_negotiable_instruments_spelled_out():
    ref = parse_statute_reference(
        "dishonour of cheque under section 138 negotiable instruments act"
    )
    assert ref is not None
    assert ref["statute"] == "ni_act"


def test_parse_constitution_article():
    ref = parse_statute_reference("Explain Article 21 of the Constitution")
    assert ref is not None
    assert ref["statute"] == "constitution"
    assert ref["section"] == "21"
    assert ref["provision"] == "article"


def test_parse_existing_acts_unchanged():
    ref = parse_statute_reference("What is Section 438 of BNS?")
    assert ref is not None
    assert ref["statute"] == "bns"
    assert ref["section"] == "438"


# ── build_citation_path_queries ─────────────────────────────────────────────────


def test_citation_queries_target_indiacode(monkeypatch):
    monkeypatch.setattr(
        "research_agent.citation_path.app_config.ENABLE_CITATION_PATH", True
    )
    qs = build_citation_path_queries("What is Section 138 NI Act?")
    assert qs
    assert qs[0].startswith("site:indiacode.nic.in")
    assert "Negotiable Instruments Act, 1881" in qs[0]
    assert "138" in qs[0]


def test_citation_queries_include_era_pairing_for_ipc(monkeypatch):
    monkeypatch.setattr(
        "research_agent.citation_path.app_config.ENABLE_CITATION_PATH", True
    )
    qs = build_citation_path_queries("Punishment under Section 420 IPC")
    assert any("BNS" in q and "equivalent" in q for q in qs)


def test_citation_queries_article(monkeypatch):
    monkeypatch.setattr(
        "research_agent.citation_path.app_config.ENABLE_CITATION_PATH", True
    )
    qs = build_citation_path_queries("Explain Article 21")
    assert qs
    assert "Constitution of India" in qs[0]
    assert "article 21" in qs[0].lower()
    # Constitution has no criminal-code era pairing.
    assert not any("equivalent" in q for q in qs)


def test_no_reference_no_queries(monkeypatch):
    monkeypatch.setattr(
        "research_agent.citation_path.app_config.ENABLE_CITATION_PATH", True
    )
    assert build_citation_path_queries("What is anticipatory bail?") == []


def test_unknown_act_no_queries(monkeypatch):
    monkeypatch.setattr(
        "research_agent.citation_path.app_config.ENABLE_CITATION_PATH", True
    )
    assert build_citation_path_queries("What does section 5 say?") == []


def test_citation_path_flag_off(monkeypatch):
    monkeypatch.setattr(
        "research_agent.citation_path.app_config.ENABLE_CITATION_PATH", False
    )
    assert build_citation_path_queries("Section 420 IPC") == []


def test_all_era_pair_codes_have_full_names():
    for code in ("ipc", "crpc", "iea", "bns", "bnss", "bsa"):
        assert code in ACT_FULL_NAMES


# ── format_law_guidance (normal-mode temporal block) ────────────────────────────


def test_law_guidance_confident_with_event_date(monkeypatch):
    monkeypatch.setattr(
        "research_agent.temporal.law_selector.app_config.ENABLE_TEMPORAL_LAW",
        True,
    )
    laws = select_applicable_law("2023-05-01", "criminal")
    text = format_law_guidance(laws, "theft case from May 2023 under IPC")
    assert "IPC" in text
    assert "Do NOT apply" in text
    assert "BNS" in text


def test_law_guidance_dual_era_without_date(monkeypatch):
    monkeypatch.setattr(
        "research_agent.temporal.law_selector.app_config.ENABLE_TEMPORAL_LAW",
        True,
    )
    laws = select_applicable_law(None, "criminal")
    text = format_law_guidance(laws, "What is the punishment for cheating under IPC 420?")
    assert text == DUAL_ERA_NOTE


def test_law_guidance_silent_for_non_criminal_query(monkeypatch):
    monkeypatch.setattr(
        "research_agent.temporal.law_selector.app_config.ENABLE_TEMPORAL_LAW",
        True,
    )
    laws = select_applicable_law(None, "criminal")
    text = format_law_guidance(laws, "What is the notice period under the Contract Act?")
    assert text == ""


def test_law_guidance_disabled(monkeypatch):
    monkeypatch.setattr(
        "research_agent.temporal.law_selector.app_config.ENABLE_TEMPORAL_LAW",
        False,
    )
    laws = select_applicable_law("2023-05-01", "criminal")
    assert format_law_guidance(laws, "Section 420 IPC") == ""
