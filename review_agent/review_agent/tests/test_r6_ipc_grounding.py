"""Wave 5b R6 — IPC grounding honesty (F3 helpers + finalize + ung exclude)."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from document_core.schemas.compliance import ComplianceFinding, ComplianceStatus, Severity
from review_agent.config import ReviewSettings
from review_agent.reports.generator import _finding_block
from review_agent.services.grounding_metrics import (
    is_cite_ungrounded,
    is_cite_verified,
    is_ipc_no_cite,
)
from review_agent.services.grounding_quote import (
    _FindingGroundState,
    finalize_grounded_finding,
    ground_findings_quotes,
)
from review_agent.services.review_artifact import build_review_artifact


def _ipc_finding(**overrides) -> ComplianceFinding:
    base = ComplianceFinding(
        finding_id="ipc-1",
        dimension_id="s1:gap",
        dimension_label="Policy Gap",
        status=ComplianceStatus.INSUFFICIENT_POLICY_CONTEXT,
        severity=Severity.INFO,
        contract_section_id="s1",
        contract_quote="",
        policy_quote="",
        rationale="No matching policy context.",
        grounded=False,
        metadata={},
    )
    return base.model_copy(update=overrides)


def _nc_finding(**overrides) -> ComplianceFinding:
    base = ComplianceFinding(
        finding_id="nc-1",
        dimension_id="s1:cap",
        dimension_label="Liability Cap",
        status=ComplianceStatus.NON_COMPLIANT,
        severity=Severity.CRITICAL,
        contract_section_id="s1",
        contract_quote="cap is $1m",
        policy_quote="cap must be $5m",
        rationale="Cap too low.",
        grounded=False,
        metadata={},
    )
    return base.model_copy(update=overrides)


# --- helpers truth table (§5.7) ---


def test_is_ipc_no_cite_empty_quotes():
    assert is_ipc_no_cite(_ipc_finding()) is True
    assert is_ipc_no_cite(_ipc_finding(contract_quote="  ", policy_quote="")) is True


def test_is_ipc_no_cite_false_when_quote_present():
    assert is_ipc_no_cite(_ipc_finding(contract_quote="some text")) is False
    assert is_ipc_no_cite(_ipc_finding(policy_quote="policy text")) is False
    assert is_ipc_no_cite(_nc_finding()) is False


def test_is_cite_ungrounded_excludes_ipc_no_cite():
    ipc = _ipc_finding(grounded=False)
    assert is_cite_ungrounded(ipc) is False
    ipc_meta = _ipc_finding(
        grounded=False,
        metadata={"grounding_skip_reason": "ipc_no_quote_claim", "cite_claim": False},
    )
    assert is_cite_ungrounded(ipc_meta) is False


def test_is_cite_ungrounded_true_for_failed_cite():
    assert is_cite_ungrounded(_nc_finding(grounded=False)) is True
    assert is_cite_ungrounded(_nc_finding(grounded=True)) is False


def test_classify_cite_ungrounded_guard_fail_after_validated():
    from review_agent.services.grounding_metrics import (
        classify_cite_ungrounded,
        is_cite_ungrounded_guard,
        is_cite_ungrounded_mcp,
    )

    f = _nc_finding(
        grounded=False,
        status=ComplianceStatus.INCONCLUSIVE,
        metadata={
            "quote_validated_at_compare": True,
            "guard_failed": True,
            "guard_repair_attempted": True,
        },
    )
    assert classify_cite_ungrounded(f) == "guard_fail_after_validated"
    assert is_cite_ungrounded_guard(f) is True
    assert is_cite_ungrounded_mcp(f) is False


def test_classify_cite_ungrounded_mcp_quote_fail():
    from review_agent.services.grounding_metrics import (
        classify_cite_ungrounded,
        is_cite_ungrounded_guard,
        is_cite_ungrounded_mcp,
    )

    f = _nc_finding(
        grounded=False,
        metadata={"grounding_failed": True, "grounding_failed_side": "policy"},
    )
    assert classify_cite_ungrounded(f) == "mcp_quote_fail"
    assert is_cite_ungrounded_mcp(f) is True
    assert is_cite_ungrounded_guard(f) is False


def test_classify_cite_ungrounded_none_when_grounded():
    from review_agent.services.grounding_metrics import classify_cite_ungrounded

    assert classify_cite_ungrounded(_nc_finding(grounded=True)) is None


def test_is_cite_ungrounded_excludes_gap_finding_no_quote():
    gap = _nc_finding(
        grounded=False,
        contract_quote="",
        policy_quote="",
        metadata={"grounding_skip_reason": "gap_finding_no_quote"},
    )
    # Not IPC status, but skip reason excludes from cite-ungrounded.
    assert is_cite_ungrounded(gap) is False


def test_is_cite_verified_excludes_ipc_and_gap():
    assert is_cite_verified(_ipc_finding(grounded=True)) is False
    assert is_cite_verified(
        _nc_finding(
            grounded=True,
            metadata={"grounding_skip_reason": "gap_finding_no_quote"},
        )
    ) is False
    assert is_cite_verified(_nc_finding(grounded=True)) is True


def test_helpers_accept_dict_payloads():
    row = {
        "status": "INSUFFICIENT_POLICY_CONTEXT",
        "contract_quote": "",
        "policy_quote": "",
        "grounded": False,
        "metadata": {"grounding_skip_reason": "ipc_no_quote_claim"},
    }
    assert is_ipc_no_cite(row) is True
    assert is_cite_ungrounded(row) is False
    assert is_cite_verified(row) is False


def test_ung_explode_guard_54_ipc_plus_5_cite_fails():
    """B3 yardstick: 54 IPC-no-cite + 5 cite fails → ung == 5 (both setting values)."""
    findings = [_ipc_finding(finding_id=f"ipc-{i}", grounded=False) for i in range(54)]
    findings.extend(
        [_nc_finding(finding_id=f"nc-{i}", grounded=False) for i in range(5)]
    )
    ung = sum(1 for f in findings if is_cite_ungrounded(f))
    assert ung == 5
    raw_false = sum(1 for f in findings if f.grounded is False)
    assert raw_false == 59  # naive count would explode


# --- finalize ---


def test_finalize_slice1_meta_grounded_true():
    settings = ReviewSettings(grounding_ipc_mark_ungrounded=False)
    out = finalize_grounded_finding(
        _FindingGroundState(finding=_ipc_finding()),
        settings=settings,
        warnings=[],
    )
    assert out is not None
    assert out.grounded is True
    assert out.metadata.get("grounding_skip_reason") == "ipc_no_quote_claim"
    assert out.metadata.get("cite_claim") is False
    assert out.metadata.get("grounding_failed") is not True


def test_finalize_slice2_grounded_false():
    settings = ReviewSettings(grounding_ipc_mark_ungrounded=True)
    out = finalize_grounded_finding(
        _FindingGroundState(finding=_ipc_finding()),
        settings=settings,
        warnings=[],
    )
    assert out is not None
    assert out.grounded is False
    assert out.metadata.get("grounding_skip_reason") == "ipc_no_quote_claim"
    assert out.metadata.get("cite_claim") is False
    assert is_cite_ungrounded(out) is False


def test_finalize_kill_switch_restores_true():
    settings = ReviewSettings(grounding_ipc_mark_ungrounded=False)
    out = finalize_grounded_finding(
        _FindingGroundState(finding=_ipc_finding(grounded=False)),
        settings=settings,
        warnings=[],
    )
    assert out is not None
    assert out.grounded is True


@pytest.mark.asyncio
async def test_ground_findings_skips_mcp_for_ipc_no_cite():
    client = MagicMock()
    client.verify_quote = AsyncMock()
    client.verify_policy_quote = AsyncMock()
    settings = ReviewSettings(
        quote_repair_enabled=False,
        grounding_ipc_mark_ungrounded=True,
    )
    states, _stats = await ground_findings_quotes(
        client,
        tenant_id="demo",
        contract_document_id=uuid4(),
        findings=[_ipc_finding()],
        settings=settings,
    )
    assert len(states) == 1
    client.verify_quote.assert_not_called()
    client.verify_policy_quote.assert_not_called()
    finalized = finalize_grounded_finding(states[0], settings=settings, warnings=[])
    assert finalized is not None
    assert finalized.grounded is False


@pytest.mark.asyncio
async def test_ipc_with_contract_quote_does_not_take_empty_coerce_path():
    """IPC + non-empty quote must fall through to verify (no skip-as-no-cite)."""
    client = MagicMock()
    client.verify_quote = AsyncMock(
        return_value=MagicMock(grounded=True, quote="quoted text", section_id="s1")
    )
    client.verify_policy_quote = AsyncMock()
    client.get_section = AsyncMock(return_value=None)
    settings = ReviewSettings(
        quote_repair_enabled=False,
        grounding_skip_compare_validated_quotes=False,
        grounding_ipc_mark_ungrounded=True,
    )
    finding = _ipc_finding(contract_quote="quoted text")
    assert is_ipc_no_cite(finding) is False
    states, _stats = await ground_findings_quotes(
        client,
        tenant_id="demo",
        contract_document_id=uuid4(),
        findings=[finding],
        settings=settings,
    )
    assert len(states) == 1
    client.verify_quote.assert_called()
    # Must not be the empty-cite coerce path (meta set only in finalize for no-cite)
    finalized = finalize_grounded_finding(states[0], settings=settings, warnings=[])
    assert finalized is not None
    assert finalized.metadata.get("grounding_skip_reason") != "ipc_no_quote_claim"


# --- ung counter / report ---


def test_artifact_ung_ignores_ipc_no_cite_when_grounded_false():
    findings = [
        _ipc_finding(
            grounded=False,
            metadata={"grounding_skip_reason": "ipc_no_quote_claim", "cite_claim": False},
        ),
        _nc_finding(grounded=False, metadata={"grounding_failed": True}),
    ]
    artifact = build_review_artifact({"tenant_id": "demo"}, findings=findings)
    assert artifact.ops.ungrounded_count == 1


def test_report_ipc_no_cite_label_not_yes_or_ungrounded():
    finding = _ipc_finding(
        grounded=False,
        metadata={"grounding_skip_reason": "ipc_no_quote_claim", "cite_claim": False},
    )
    block = "\n".join(_finding_block(finding))
    assert "**Grounded:** n/a" in block
    assert "no cite to verify" in block
    assert "Grounded: yes" not in block
    assert "(ungrounded)" not in block
