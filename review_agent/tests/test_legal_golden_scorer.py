"""Tests for Phase 6 legal golden loader and structural scorer."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from review_agent.services.legal_golden_loader import (
    load_golden_items,
    load_manifest,
    resolve_pack,
    validate_golden_fixture_pointers,
)
from review_agent.services.legal_golden_scorer import (
    build_findings_diag,
    build_structural_scorecard,
    classify_grounding_bucket,
    score_direct_review,
    score_platform_response,
)

SNAPSHOTS = Path(__file__).resolve().parent / "fixtures" / "legal_golden_snapshots_v1"


def _load_snapshot(name: str) -> dict:
    return json.loads((SNAPSHOTS / name).read_text(encoding="utf-8"))


def test_manifest_resolves_acme_pack():
    pack = resolve_pack("acme_nda_ms")
    assert pack.tenant_id == "acme-nda-clean"
    assert "Acme Corp" in pack.contract.contract_text
    assert len(pack.policy_sync_bodies) == 3
    assert all(p["text"] for p in pack.policy_paste_bodies)


def test_manifest_resolves_mutual_cda_pack():
    pack = resolve_pack("mutual_cda_playbook")
    assert pack.tenant_id == "mutual-cda-golden"
    assert "MUTUAL CONFIDENTIAL" in pack.contract.contract_text
    assert len(pack.policy_sync_bodies) == 2


def test_golden_v1_has_30_items_and_lane_counts():
    items = load_golden_items()
    assert len(items) == 30
    lanes = {}
    for it in items:
        lanes[it["lane"]] = lanes.get(it["lane"], 0) + 1
    assert lanes == {
        "contract_qa": 8,
        "policy_compare": 10,
        "scoped_check": 8,
        "adhoc_test": 4,
    }


def test_validate_golden_fixture_pointers_clean():
    problems = validate_golden_fixture_pointers()
    assert problems == []


def test_no_vsa_in_case2_golden():
    items = load_golden_items()
    for it in items:
        if it["lane"] == "policy_compare":
            assert it["contract_id"] != "vra_vsa"
            assert it["policy_pack_id"] != "vra_vsa_playbook"


def test_scorer_snapshot_c2_structural_pass():
    snap = _load_snapshot("c2_acme_structural_pass.json")
    item = {k: v for k, v in snap.items() if k not in ("review", "contract_text_excerpt")}
    score = score_direct_review(
        item,
        snap["review"],
        contract_text=snap["contract_text_excerpt"],
        elapsed_s=120.0,
    )
    assert score.evaluable
    assert score.structural_pass
    assert all(g.passed for g in score.gates if g.gate_id in ("G-01", "G-02", "G-03", "G-07"))


def test_scorer_snapshot_c1_structural_pass():
    snap = _load_snapshot("c1_acme_structural_pass.json")
    item = {k: v for k, v in snap.items() if k not in ("response", "contract_text_excerpt")}
    resp = snap["response"]
    score = score_platform_response(
        item,
        response_usable=resp["response_usable"],
        incomplete=resp["incomplete"],
        error_code=resp.get("error_code"),
        success=True,
        output_md=resp["output"],
        artifacts=resp["artifacts"],
        contract_text=snap["contract_text_excerpt"],
        elapsed_s=5.0,
    )
    assert score.structural_pass


def test_scorer_unevaluable_when_response_usable_false():
    snap = _load_snapshot("c2_acme_structural_pass.json")
    item = {k: v for k, v in snap.items() if k not in ("review", "contract_text_excerpt")}
    review = dict(snap["review"])
    review["response_usable"] = False
    score = score_direct_review(item, review, contract_text=snap["contract_text_excerpt"], elapsed_s=1.0)
    assert not score.evaluable
    assert not score.structural_pass


def test_timeout_stub_is_incomplete_unevaluable():
    item = {
        "item_id": "C2-xecurify-retention-01",
        "lane": "policy_compare",
        "structural_gates": {
            "require_response_usable": True,
            "require_grounded_quotes": True,
            "min_findings": 1,
        },
    }
    review = {
        "tenant_id": "xecurify-demo",
        "findings": [],
        "warnings": ["review_timeout after 600s"],
        "compliance_stats": {"review_timeout": True, "review_timeout_seconds": 600},
    }
    score = score_direct_review(item, review, contract_text="x" * 100, elapsed_s=628.0)
    assert not score.evaluable
    assert any(g.gate_id == "G-02" and not g.passed for g in score.gates)


def test_build_structural_scorecard():
    snap = _load_snapshot("c2_acme_structural_pass.json")
    item = {k: v for k, v in snap.items() if k not in ("review", "contract_text_excerpt")}
    s1 = score_direct_review(item, snap["review"], contract_text=snap["contract_text_excerpt"], elapsed_s=1.0)
    card = build_structural_scorecard([s1])
    assert card["structural_pass"] == 1
    assert card["by_lane"]["policy_compare"]["structural_pass"] == 1


def test_manifest_schema_version():
    manifest = load_manifest()
    assert manifest["schema_version"] == "1.0"
    assert "acme_nda_ms" in manifest["packs"]


def test_document_mcp_base_url_from_env(monkeypatch):
    from review_agent.services.legal_golden_runner import document_mcp_base_url_from_env

    monkeypatch.delenv("DOCUMENT_SERVER_URL", raising=False)
    monkeypatch.delenv("DOCUMENT_MCP_URL", raising=False)
    assert document_mcp_base_url_from_env() == "http://localhost:8003"
    monkeypatch.setenv("DOCUMENT_SERVER_URL", "http://staging-mcp:8003")
    assert document_mcp_base_url_from_env() == "http://staging-mcp:8003"


def test_scorer_accepts_compliance_finding_models():
    from document_core.schemas.compliance import ComplianceFinding, ComplianceStatus, Severity

    finding = ComplianceFinding(
        finding_id="f-1",
        dimension_id="8.2:x",
        dimension_label="Liability",
        status=ComplianceStatus.COMPLIANT,
        severity=Severity.INFO,
        contract_quote="Limitation of Liability cap applies.",
        grounded=True,
    )
    item = {
        "item_id": "C2-test",
        "lane": "policy_compare",
        "structural_gates": {"require_response_usable": True, "acceptable_soft_fail": False},
    }
    review = {
        "response_usable": True,
        "report": {
            "summary_markdown": "# Review\n\nAssistive review only — not legal advice.\n",
            "findings": [finding],
        },
        "counsel_highlights_status": "empty",
        "obligations_status": "ok",
    }
    score = score_direct_review(
        item,
        review,
        contract_text="Limitation of Liability cap applies. Additional terms.",
        elapsed_s=10.0,
    )
    assert score.evaluable
    assert score.structural_pass


def test_g01_fails_when_incomplete_markdown_even_if_review_usable_true():
    """Production-safe: G-01 must align with G-02 incomplete."""
    item = {
        "item_id": "C2-test",
        "lane": "policy_compare",
        "structural_gates": {"require_response_usable": True, "acceptable_soft_fail": False},
    }
    review = {
        "response_usable": True,
        "report": {
            "summary_markdown": "# Review\n\n**REVIEW INCOMPLETE:** section gap\n\nAssistive review only\n",
            "findings": [],
        },
        "counsel_highlights_status": "empty",
        "obligations_status": "ok",
    }
    score = score_direct_review(
        item,
        review,
        contract_text="Some contract text.",
        elapsed_s=10.0,
    )
    g01 = next(g for g in score.gates if g.gate_id == "G-01")
    g02 = next(g for g in score.gates if g.gate_id == "G-02")
    assert not g02.passed
    assert not g01.passed
    assert not score.structural_pass


def test_classify_grounding_bucket_b3_gap_type():
    assert (
        classify_grounding_bucket(
            status="COMPLIANT",
            grounded=False,
            gap_type="coverage_backfill",
            quote_in_fixture=True,
            quote_in_ingest=True,
            has_quote=False,
        )
        == "B3"
    )


def test_classify_grounding_bucket_b1_fixture_miss_ingest_hit():
    assert (
        classify_grounding_bucket(
            status="COMPLIANT",
            grounded=True,
            gap_type="",
            quote_in_fixture=False,
            quote_in_ingest=True,
            has_quote=True,
        )
        == "B1"
    )


def test_classify_grounding_bucket_b2_ungrounded():
    assert (
        classify_grounding_bucket(
            status="NON_COMPLIANT",
            grounded=False,
            gap_type="",
            quote_in_fixture=True,
            quote_in_ingest=True,
            has_quote=True,
        )
        == "B2"
    )


def test_g04_uses_production_quote_normalize():
    """G-04 must use quote_matches — newline vs space is not an ungrounded quote."""
    fixture = (
        "Control and deletion rights\n"
        "(1) Within fourteen (14) days after written request by WmD, "
        "the Partner shall return to WmD all available Confidential Information."
    )
    quote = (
        "deletion rights (1) Within fourteen (14) days after written request by WmD, "
        "the Partner shall return"
    )
    item = {
        "item_id": "C2-wmd-normalize",
        "lane": "policy_compare",
        "structural_gates": {
            "require_response_usable": True,
            "require_grounded_quotes": True,
            "min_findings": 1,
            "acceptable_soft_fail": False,
        },
    }
    finding = {
        "dimension_label": "Return or Destruction",
        "status": "COMPLIANT",
        "grounded": True,
        "contract_quote": quote,
        "metadata": {},
    }
    review = {
        "response_usable": True,
        "incomplete": False,
        "report": {
            "summary_markdown": "# Review\n\nAssistive review only — not legal advice.\n",
            "findings": [finding],
        },
        "counsel_highlights_status": "empty",
        "obligations_status": "ok",
    }
    assert quote not in fixture  # raw differs
    score = score_direct_review(item, review, contract_text=fixture, elapsed_s=10.0)
    g04 = next(g for g in score.gates if g.gate_id == "G-04")
    assert g04.passed
    diag = build_findings_diag(review, contract_text=fixture, item_id="C2-wmd-normalize")
    assert diag["g04_fail_count"] == 0
    assert diag["findings"][0]["quote_in_fixture"] is True


def test_score_prefers_grounded_findings_over_pre_grounding_findings():
    """LangGraph state keeps pre-grounding findings; G-05 must use grounded list."""
    contract = "Limitation of Liability cap applies. Additional terms for grounding."
    item = {
        "item_id": "C2-grounded-source",
        "lane": "policy_compare",
        "structural_gates": {
            "require_response_usable": True,
            "require_grounded_quotes": True,
            "min_findings": 1,
            "acceptable_soft_fail": False,
        },
    }
    pre_grounding = {
        "dimension_label": "Limitation of Liability",
        "status": "COMPLIANT",
        "grounded": False,
        "contract_quote": "Limitation of Liability cap applies",
        "metadata": {"quote_validated_at_compare": True},
    }
    post_grounding = {
        **pre_grounding,
        "grounded": True,
        "metadata": {"quote_validated_at_compare": True, "source": "obligation_compare"},
    }
    review = {
        "response_usable": True,
        "incomplete": False,
        "findings": [pre_grounding],
        "grounded_findings": [post_grounding],
        "report": {
            "summary_markdown": "# Review\n\nAssistive review only — not legal advice.\n",
            "findings": [post_grounding],
        },
        "counsel_highlights_status": "empty",
        "obligations_status": "ok",
    }
    score = score_direct_review(item, review, contract_text=contract, elapsed_s=10.0)
    g05 = next(g for g in score.gates if g.gate_id == "G-05")
    g04 = next(g for g in score.gates if g.gate_id == "G-04")
    assert g04.passed
    assert g05.passed
    assert score.structural_pass

    diag = build_findings_diag(review, contract_text=contract, item_id="C2-grounded-source")
    assert diag["g05_fail_count"] == 0
    assert diag["findings"][0]["grounded"] is True
    assert diag["findings_source"] == "report"
    assert diag["divergence_warn"] is True
    assert diag["grounded_true_count"] == 1
    assert diag["pre_grounding_grounded_true_count"] == 0


def test_build_findings_diag_flags_g04_g05():
    fixture = "Section text with exact phrase Liability Cap applies."
    review = {
        "response_usable": True,
        "incomplete": False,
        "contract_text": fixture,
        "findings": [
            {
                "dimension_label": "Liability",
                "status": "COMPLIANT",
                "grounded": False,
                "contract_quote": "Liability Cap applies",
                "metadata": {"grounding_failed": True},
            },
            {
                "dimension_label": "Backfill",
                "status": "COMPLIANT",
                "grounded": False,
                "contract_quote": "",
                "metadata": {"gap_type": "coverage_backfill"},
            },
        ],
    }
    diag = build_findings_diag(review, contract_text=fixture, item_id="C2-test")
    assert diag["findings_total"] == 2
    assert diag["g05_fail_count"] == 2
    buckets = {row["dimension_label"]: row["bucket"] for row in diag["findings"]}
    assert buckets["Liability"] == "B2"
    assert buckets["Backfill"] == "B3"
