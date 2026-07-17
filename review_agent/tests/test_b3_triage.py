"""Unit tests for B3-R0 triage classifier + live refine helpers."""

from unittest.mock import AsyncMock, MagicMock

import pytest

from review_agent.services.b3_triage import (
    classify_b3_sub,
    refine_b3_sub_with_live,
    triage_dump,
)
from review_agent.services.grounding_quote import (
    _merge_side_grounding_meta,
    _side_grounding_meta_key,
)


def test_classify_b3c_compare_validated_no_repair():
    row = {
        "bucket": "B3_contract_mcp_fail",
        "contract_quote_len": 80,
        "contract_quote_head": "This Agreement may be amended only in writing.",
        "meta": {
            "quote_validated_at_compare": True,
            "grounding_failed": True,
        },
    }
    assert classify_b3_sub(row) == "B3c"


def test_classify_b3b_repair_attempted():
    row = {
        "bucket": "B3_contract_mcp_fail",
        "contract_quote_len": 100,
        "contract_quote_head": "The Vendor shall not access Personal Data.",
        "meta": {
            "quote_validated_at_compare": True,
            "grounding_repair_attempted": True,
            "grounding_failed": True,
        },
    }
    assert classify_b3_sub(row) == "B3b"


def test_classify_b3f_bullet():
    row = {
        "bucket": "B3_contract_mcp_fail",
        "contract_quote_len": 120,
        "contract_quote_head": "• Limit access to Confidential Information to employees",
        "meta": {"quote_validated_at_compare": True},
    }
    assert classify_b3_sub(row) == "B3f"


def test_triage_provisional_gate():
    dump = {
        "archive": "x",
        "total_ungrounded": 3,
        "findings": [
            {
                "case_id": "a",
                "bucket": "B3_contract_mcp_fail",
                "contract_quote_len": 40,
                "contract_quote_head": "Notice shall become effective.",
                "meta": {"quote_validated_at_compare": True},
            },
            {
                "case_id": "b",
                "bucket": "B3_contract_mcp_fail",
                "contract_quote_len": 40,
                "contract_quote_head": "Each Party shall comply with laws.",
                "meta": {"quote_validated_at_compare": True},
            },
            {
                "case_id": "c",
                "bucket": "B3_contract_mcp_fail",
                "contract_quote_len": 40,
                "contract_quote_head": "Vendor engagement purpose statement.",
                "meta": {"quote_validated_at_compare": True},
            },
        ],
    }
    report = triage_dump(dump)
    assert report["b3a_plus_b3c"] == 3
    assert report["provisional_code_gate_pass"] is True


def test_refine_live_empty_section():
    assert (
        refine_b3_sub_with_live(
            "B3c",
            failed_side="policy",
            live_contract=None,
            live_policy={"section_empty": True, "error": None},
        )
        == "B3_empty_section"
    )


def test_classify_r10_section_missing():
    row = {
        "bucket": "B3_contract_mcp_fail",
        "contract_quote_len": 80,
        "contract_quote_head": "All Company Information shall be protected.",
        "meta": {
            "grounding_empty_section": True,
            "grounding_section_missing": True,
            "prior_policy_section_id": "4",
        },
    }
    assert classify_b3_sub(row) == "B3_section_missing"


def test_classify_r10_section_blank():
    row = {
        "bucket": "B3_contract_mcp_fail",
        "contract_quote_len": 80,
        "contract_quote_head": "All Company Information shall be protected.",
        "meta": {
            "grounding_empty_section": True,
            "grounding_section_blank_text": True,
        },
    }
    assert classify_b3_sub(row) == "B3_section_blank"


def test_classify_r10_section_ambiguous():
    row = {
        "bucket": "B3_contract_mcp_fail",
        "contract_quote_len": 80,
        "contract_quote_head": "All Company Information shall be protected.",
        "meta": {
            "grounding_empty_section": True,
            "grounding_section_missing": True,
            "grounding_section_resolve_reason": "ambiguous",
        },
    }
    assert classify_b3_sub(row) == "B3_section_ambiguous"


def test_triage_dump_r10_counters():
    dump = {
        "archive": "r10",
        "total_ungrounded": 2,
        "findings": [
            {
                "case_id": "a",
                "bucket": "B3_contract_mcp_fail",
                "contract_quote_len": 40,
                "contract_quote_head": "Notice shall become effective.",
                "meta": {
                    "grounding_empty_section": True,
                    "grounding_section_missing": True,
                },
            },
            {
                "case_id": "b",
                "bucket": "B3_contract_mcp_fail",
                "contract_quote_len": 40,
                "contract_quote_head": "Each Party shall comply with laws.",
                "meta": {
                    "grounding_empty_section": True,
                    "grounding_section_resolve_reason": "ambiguous",
                },
            },
        ],
    }
    report = triage_dump(dump)
    assert report["empty_section_count"] == 2
    assert report["r10_section_ambiguous"] == 1
    assert report["by_b3_sub"]["B3_section_missing"] == 1
    assert report["by_b3_sub"]["B3_section_ambiguous"] == 1


def test_refine_live_keeps_offline_on_error():
    assert (
        refine_b3_sub_with_live(
            "B3c",
            failed_side="contract",
            live_contract={"error": "TimeoutError: x", "section_empty": False},
            live_policy=None,
        )
        == "B3c"
    )


def test_refine_live_disambiguates_b3a_vs_b3e():
    assert (
        refine_b3_sub_with_live(
            "B3a_or_B3e",
            failed_side="contract",
            live_contract={
                "error": None,
                "section_empty": False,
                "substring": False,
                "anchor_candidate": True,
                "mcp_grounded": False,
            },
            live_policy=None,
        )
        == "B3a"
    )
    assert (
        refine_b3_sub_with_live(
            "B3a_or_B3e",
            failed_side="contract",
            live_contract={
                "error": None,
                "section_empty": False,
                "substring": False,
                "anchor_candidate": False,
                "mcp_grounded": False,
            },
            live_policy=None,
        )
        == "B3e"
    )


def test_refine_live_mcp_pass():
    assert (
        refine_b3_sub_with_live(
            "B3c",
            failed_side="contract",
            live_contract={
                "error": None,
                "section_empty": False,
                "mcp_grounded": True,
                "mcp_section_match": True,
            },
            live_policy=None,
        )
        == "B3_live_mcp_pass"
    )


def test_refine_live_unknown_requires_all_checked_sides_to_pass():
    assert (
        refine_b3_sub_with_live(
            "B3c",
            failed_side="unknown",
            live_contract={
                "error": None,
                "section_empty": False,
                "mcp_grounded": True,
                "mcp_section_match": True,
            },
            live_policy={
                "error": None,
                "section_empty": False,
                "mcp_grounded": False,
                "mcp_section_match": False,
            },
        )
        == "B3c"
    )


def test_b3_r7_meta_prefix_dual_write():
    assert _side_grounding_meta_key("contract", "grounding_anchor_used") == (
        "contract_grounding_anchor_used"
    )
    assert _side_grounding_meta_key("policy", "b3_anchor_count") == (
        "policy_grounding_b3_anchor_count"
    )
    out: dict = {}
    _merge_side_grounding_meta(
        out, {"grounding_anchor_used": True, "b3_anchor_count": 1}, side="contract"
    )
    _merge_side_grounding_meta(
        out, {"grounding_anchor_used": False, "b3_anchor_count": 0}, side="policy"
    )
    assert out["contract_grounding_anchor_used"] is True
    assert out["policy_grounding_anchor_used"] is False
    # Legacy last-writer (policy) still present for dump compat
    assert out["grounding_anchor_used"] is False
    assert out["contract_grounding_b3_anchor_count"] == 1
    assert out["policy_grounding_b3_anchor_count"] == 0


@pytest.mark.asyncio
async def test_spotcheck_side_missing_ids():
    from review_agent.services.b3_triage import _spotcheck_side

    client = MagicMock()
    client.get_section = AsyncMock()
    client.verify_quote = AsyncMock()
    out = await _spotcheck_side(
        client,
        tenant_id="",
        document_id=None,
        section_id="1",
        quote="hello",
        verify_fn=client.verify_quote,
    )
    assert out["error"] == "missing_ids_or_quote"
    client.get_section.assert_not_called()
