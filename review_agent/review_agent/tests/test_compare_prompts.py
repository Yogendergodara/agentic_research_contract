"""Tests for PR-1 compare prompt calibration + decisive-bias opt-in loader."""

from pathlib import Path

from review_agent.config import ReviewSettings
from review_agent.services.compare_prompt_loader import (
    active_compare_prompt_labels,
    obligation_compare_prompt_path,
    section_compare_prompt_path,
)

_PROMPTS = Path(__file__).resolve().parent.parent / "review_agent" / "prompts"


def test_section_prompt_no_five_findings_contradiction():
    text = (_PROMPTS / "section_compare.md").read_text(encoding="utf-8")
    assert "up to 5 findings" not in text.lower()
    assert "at most 4 findings" in text.lower()


def test_section_prompt_requires_one_per_section():
    text = (_PROMPTS / "section_compare.md").read_text(encoding="utf-8")
    assert "at least one" in text.lower()
    assert "section_id" in text


def test_section_prompt_truncation_instruction():
    text = (_PROMPTS / "section_compare.md").read_text(encoding="utf-8")
    assert "[truncated]" in text


def test_section_prompt_softened_topic_mismatch():
    text = (_PROMPTS / "section_compare.md").read_text(encoding="utf-8")
    assert "Retrieval already scoped" in text
    assert "Partial overlap" in text


def test_obligation_prompt_v2_quote_downgrade_warning():
    text = (_PROMPTS / "obligation_compare_v2.md").read_text(encoding="utf-8")
    assert "downgrades to INCONCLUSIVE" in text
    assert "preferred_position" in text
    assert "adopts or references" in text


def test_obligation_prompt_v2_batch_coverage():
    text = (_PROMPTS / "obligation_compare_v2.md").read_text(encoding="utf-8")
    assert "up to 24" in text
    assert "every obligation_id" in text.lower()
    assert "POLICY_CONFLICT" in text


def test_obligation_prompt_v1_single_obligation():
    text = (_PROMPTS / "obligation_compare_v1.md").read_text(encoding="utf-8")
    assert "single contract obligation" in text.lower()
    assert "up to 24" not in text


def test_obligation_prompt_loader_default_v1():
    cfg = ReviewSettings(obligation_compare_prompt_v2_enabled=False)
    assert obligation_compare_prompt_path(cfg).name == "obligation_compare_v1.md"


def test_obligation_extract_prompt_field_rules():
    text = (_PROMPTS / "obligation_extract.md").read_text(encoding="utf-8")
    assert "verbatim substring" in text
    assert "do not use `general`" in text
    assert "## USER" not in text


def test_semantic_routing_planner_prompt_batch_coverage():
    text = (_PROMPTS / "semantic_routing_planner.md").read_text(encoding="utf-8")
    assert "every obligation_id" in text.lower() or "one plan per obligation_id" in text.lower()
    assert "explicit_policy_mentions" in text
    assert "[truncated]" in text
    assert "do not output document_id" in text.lower()


def test_compliance_review_archived():
    assert not (_PROMPTS / "compliance_review.md").exists()
    assert (_PROMPTS / "archive" / "compliance_review.md").exists()


def test_default_prompts_unchanged_partial_overlap_line():
    """Prod default keeps strict partial-overlap → INCONCLUSIVE wording."""
    text = (_PROMPTS / "section_compare.md").read_text(encoding="utf-8")
    assert "Partial overlap → `INCONCLUSIVE`" in text


def test_decisive_section_prompt_keeps_grounding_and_silence_rules():
    text = (_PROMPTS / "section_compare_decisive.md").read_text(encoding="utf-8")
    assert "automatically downgraded to INCONCLUSIVE" in text
    assert "silent" in text.lower() and "INCONCLUSIVE" in text
    assert "exact, verbatim substring" in text
    assert "clearly different legal topic" in text
    assert "Partial overlap → `INCONCLUSIVE`" not in text
    assert "primary requirement" in text.lower()


def test_loader_flag_off_uses_default_paths():
    cfg = ReviewSettings(
        compare_decisive_bias_enabled=False,
        obligation_compare_prompt_v2_enabled=False,
    )
    assert section_compare_prompt_path(cfg).name == "section_compare.md"
    assert obligation_compare_prompt_path(cfg).name == "obligation_compare_v1.md"
    labels = active_compare_prompt_labels(cfg)
    assert labels["section"] == "default"
    assert labels["obligation"] == "v1"
    assert labels["compare_decisive_bias_enabled"] == "false"


def test_loader_flag_on_uses_decisive_paths():
    cfg = ReviewSettings(
        compare_decisive_bias_enabled=True,
        obligation_compare_prompt_v2_enabled=False,
    )
    assert section_compare_prompt_path(cfg).name == "section_compare_decisive.md"
    assert obligation_compare_prompt_path(cfg).name == "obligation_compare_v1_decisive.md"
    labels = active_compare_prompt_labels(cfg)
    assert labels["section"] == "decisive"
    assert labels["obligation"] == "v1+decisive"
    assert labels["compare_decisive_bias_enabled"] == "true"


def test_loader_flag_on_v2_uses_v2_decisive():
    cfg = ReviewSettings(
        compare_decisive_bias_enabled=True,
        obligation_compare_prompt_v2_enabled=True,
    )
    assert obligation_compare_prompt_path(cfg).name == "obligation_compare_v2_decisive.md"
    assert active_compare_prompt_labels(cfg)["obligation"] == "v2+decisive"


def test_decisive_obligation_v2_keeps_quote_downgrade():
    text = (_PROMPTS / "obligation_compare_v2_decisive.md").read_text(encoding="utf-8")
    assert "downgrades to INCONCLUSIVE" in text
    assert "Do **not** default to INCONCLUSIVE" in text
    assert "clearly different legal topic" in text
