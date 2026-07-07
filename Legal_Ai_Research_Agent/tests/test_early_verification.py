"""Tests for pre-LLM early verification screen."""

from unittest.mock import patch

from deep_research_from_scratch.report_verification import screen_findings_pre_llm
from deep_research_from_scratch.source_registry import RetrievedSource


def test_screen_findings_flags_ungrounded_case(monkeypatch):
    monkeypatch.setattr(
        "deep_research_from_scratch.report_verification.app_config.ENABLE_EARLY_VERIFICATION",
        True,
    )
    findings = "As held in Fake Party v State of Nowhere, bail must be granted."
    sources = [
        RetrievedSource(
            url="https://indiacode.nic.in/section/1",
            title="BNS",
            excerpt="Section 438 anticipatory bail",
            fetched=True,
            source_type="indiacode",
        )
    ]
    result = screen_findings_pre_llm(findings, sources)
    assert result["high_risk_count"] >= 1
    assert result["ready_for_llm"] is False
    assert any(r["risk_level"] == "high" for r in result["hallucination_risks"])


def test_screen_findings_passes_grounded_content(monkeypatch):
    monkeypatch.setattr(
        "deep_research_from_scratch.report_verification.app_config.ENABLE_EARLY_VERIFICATION",
        True,
    )
    findings = "Section 438 provides anticipatory bail under BNS."
    sources = [
        RetrievedSource(
            url="https://indiacode.nic.in/section/438",
            title="BNS Section 438",
            excerpt="SECTION 438 Anticipatory bail may be granted",
            fetched=True,
            source_type="indiacode",
        )
    ]
    result = screen_findings_pre_llm(findings, sources)
    assert result["ready_for_llm"] is True
    assert result["recommendation"] == "Proceed"


def test_screen_findings_disabled(monkeypatch):
    monkeypatch.setattr(
        "deep_research_from_scratch.report_verification.app_config.ENABLE_EARLY_VERIFICATION",
        False,
    )
    result = screen_findings_pre_llm("anything", [])
    assert result["ready_for_llm"] is True
