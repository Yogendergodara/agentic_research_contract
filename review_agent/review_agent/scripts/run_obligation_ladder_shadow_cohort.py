#!/usr/bin/env python3
"""Phase C L1 — offline obligation ladder shadow cohort (acceptance_eligible=false).

Runs deterministic early-exit / shadow scenarios through retrieve_for_obligation
with obligation_retrieval_ladder_shadow_enabled=True. Does not change product
defaults; does not claim acceptance.

Usage (from review_agent root):
  python scripts/run_obligation_ladder_shadow_cohort.py
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock
from uuid import uuid4

# Path setup aligned with other review_agent scripts / tests.
_REVIEW_ROOT = Path(__file__).resolve().parents[1]
_LEGAL_ROOT = _REVIEW_ROOT.parents[1]
for candidate in (_REVIEW_ROOT, _LEGAL_ROOT / "document_core", _LEGAL_ROOT):
    if candidate.is_dir() and str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))

from document_core.schemas.chunk import ChunkRole, DocumentKind, IndexedChunk, RetrievalHit
from review_agent.config import ReviewSettings, build_runtime_settings_snapshot, resolve_retrieval_profile_label
from review_agent.schemas.obligation import ContractObligation
from review_agent.schemas.routing_plan import CatalogMatchResult, ObligationRoutingPlan
from review_agent.services.obligation_retrieval import retrieve_for_obligation

OUT_DEFAULT = (
    _LEGAL_ROOT
    / "temp_java_sync"
    / "outputs"
    / "phase_c_l1_shadow"
)


def _hit(
    doc_id: str,
    *,
    chunk_id: str,
    score: float,
    title: str,
    text: str,
    categories: list[str] | None = None,
) -> RetrievalHit:
    chunk = IndexedChunk(
        chunk_id=chunk_id,
        document_id=__import__("uuid").UUID(doc_id),
        tenant_id="phase-c-l1-shadow",
        kind=DocumentKind.POLICY,
        chunk_role=ChunkRole.PARENT,
        section_id="1",
        section_path="1",
        title=title,
        text=text,
        metadata={"categories": categories or []},
    )
    return RetrievalHit(parent_chunk=chunk, matched_child_ids=[], score=score)


def _settings(**kwargs: Any) -> ReviewSettings:
    defaults: dict[str, Any] = {
        "retrieval_relevance_gate_enabled": True,
        "retrieval_coverage_filter_aligned": True,
        "obligation_retrieval_adaptive_ladder": True,
        "obligation_retrieval_parallel_queries": False,
        "obligation_retrieval_max_queries": 3,
        "obligation_retrieval_keep_best_fallback": True,
        "obligation_retrieval_ladder_shadow_enabled": True,
        "obligation_retrieval_exit_after_relevance_enabled": False,
        "obligation_retrieval_family_coverage_exit_enabled": False,
        "obligation_retrieval_ladder_exit_min_score": None,
        "obligation_relevance_fallback_on_overlap_miss": False,
        "evidence_min_hits": 1,
        "evidence_min_score": 0.35,
    }
    defaults.update(kwargs)
    return ReviewSettings(**defaults)


def _scenarios() -> list[dict[str, Any]]:
    """Locked eng cohort shapes for C1 branching (not counsel-labeled)."""
    doc_a = str(uuid4())
    doc_b = str(uuid4())
    doc_c = str(uuid4())
    return [
        {
            "id": "obl1a_empty_after_relevance",
            "branch_hint": "C1b",
            "description": "Raw early exit ≥0.35 but relevance drops all; later query recovers.",
            "queries": ["q1 weak tangential", "q2 on topic", "q3 expand"],
            "obligation_type": "privacy",
            "text": "Comply with Privacy Policy retention and deletion rules.",
            "mentions": ["privacy policy"],
            "responses": {
                "q1 weak tangential": [
                    _hit(
                        doc_a,
                        chunk_id="offtopic",
                        score=0.72,
                        title="Incident Response Plan",
                        text="notify customer of security incident within 8 hours",
                        categories=["incident"],
                    )
                ],
                "q2 on topic": [
                    _hit(
                        doc_b,
                        chunk_id="privacy",
                        score=0.81,
                        title="Privacy Policy",
                        text="privacy retention deletion personal data",
                        categories=["privacy"],
                    )
                ],
                "q3 expand": [
                    _hit(
                        doc_b,
                        chunk_id="privacy2",
                        score=0.77,
                        title="Privacy Policy",
                        text="data subject rights retention schedule",
                        categories=["privacy"],
                    )
                ],
            },
            "doc_ids": [doc_a, doc_b],
        },
        {
            "id": "shadow_improves_better_later_score",
            "branch_hint": "C1b_or_measure",
            "description": "Early exit keeps a weaker on-family hit; later query scores higher.",
            "queries": ["q1 payment fees", "q2 late fee interest", "q3 invoice"],
            "obligation_type": "payment",
            "text": "Customer shall pay invoices within thirty days.",
            "mentions": [],
            "responses": {
                "q1 payment fees": [
                    _hit(
                        doc_a,
                        chunk_id="pay1",
                        score=0.55,
                        title="Payment Terms Policy",
                        text="customer shall pay fees invoices net thirty",
                        categories=["payment"],
                    )
                ],
                "q2 late fee interest": [
                    _hit(
                        doc_b,
                        chunk_id="pay2",
                        score=0.91,
                        title="Payment Terms Policy",
                        text="late fee interest payment terms invoices",
                        categories=["payment"],
                    )
                ],
                "q3 invoice": [
                    _hit(
                        doc_b,
                        chunk_id="pay3",
                        score=0.70,
                        title="Payment Terms Policy",
                        text="invoice payment schedule",
                        categories=["payment"],
                    )
                ],
            },
            "doc_ids": [doc_a, doc_b],
        },
        {
            "id": "early_exit_already_good_no_improve",
            "branch_hint": "STOP_or_measure",
            "description": "Strong first hit; shadow remaining does not improve.",
            "queries": ["q1 encryption controls", "q2 access control", "q3 logging"],
            "obligation_type": "security",
            "text": "Implement encryption and access controls per Security Practices Policy.",
            "mentions": ["security practices policy"],
            "responses": {
                "q1 encryption controls": [
                    _hit(
                        doc_a,
                        chunk_id="sec1",
                        score=0.93,
                        title="Security Practices Policy",
                        text="encryption access controls security practices",
                        categories=["security"],
                    )
                ],
                "q2 access control": [
                    _hit(
                        doc_a,
                        chunk_id="sec2",
                        score=0.60,
                        title="Security Practices Policy",
                        text="access control least privilege",
                        categories=["security"],
                    )
                ],
                "q3 logging": [
                    _hit(
                        doc_c,
                        chunk_id="sec3",
                        score=0.40,
                        title="Logging Standard",
                        text="audit logging retention",
                        categories=["security"],
                    )
                ],
            },
            "doc_ids": [doc_a, doc_c],
        },
        {
            "id": "raw_floor_weak_no_early_exit",
            "branch_hint": "C2",
            "description": "Q1 below evidence_min_score — ladder continues (no shadow early-exit).",
            "queries": ["q1 weak", "q2 strong", "q3 more"],
            "obligation_type": "incident",
            "text": "Notify within 24 hours of a security incident.",
            "mentions": [],
            "responses": {
                "q1 weak": [
                    _hit(
                        doc_a,
                        chunk_id="w1",
                        score=0.20,
                        title="Incident Response Plan",
                        text="incident response overview",
                        categories=["incident"],
                    )
                ],
                "q2 strong": [
                    _hit(
                        doc_a,
                        chunk_id="w2",
                        score=0.88,
                        title="Incident Response Plan",
                        text="notify customer within 24 hours security incident",
                        categories=["incident"],
                    )
                ],
                "q3 more": [
                    _hit(
                        doc_a,
                        chunk_id="w3",
                        score=0.70,
                        title="Incident Response Plan",
                        text="breach notification timeline",
                        categories=["incident"],
                    )
                ],
            },
            "doc_ids": [doc_a],
        },
        {
            "id": "mention_family_miss_high_score",
            "branch_hint": "C3",
            "description": "High-score early exit on wrong family vs explicit Privacy Policy mention.",
            "queries": ["q1 security practices", "q2 privacy retention", "q3 deletion"],
            "obligation_type": "privacy",
            "text": "Comply with the Privacy Policy including retention schedules.",
            "mentions": ["privacy policy"],
            "responses": {
                "q1 security practices": [
                    _hit(
                        doc_a,
                        chunk_id="sec_wrong",
                        score=0.80,
                        title="Security Practices Policy",
                        text="security practices encryption access",
                        categories=["security"],
                    )
                ],
                "q2 privacy retention": [
                    _hit(
                        doc_b,
                        chunk_id="priv_ok",
                        score=0.85,
                        title="Privacy Policy",
                        text="privacy policy retention schedules personal data",
                        categories=["privacy"],
                    )
                ],
                "q3 deletion": [
                    _hit(
                        doc_b,
                        chunk_id="priv2",
                        score=0.78,
                        title="Privacy Policy",
                        text="secure deletion retention",
                        categories=["privacy"],
                    )
                ],
            },
            "doc_ids": [doc_a, doc_b],
        },
        {
            "id": "keep_best_masks_overlap_miss",
            "branch_hint": "OBL6_pin",
            "description": "Overlap miss with keep-best ON may retain weak hit (pin keep-best in arms).",
            "queries": ["q1 liability cap", "q2 indemnify", "q3 insurance"],
            "obligation_type": "liability",
            "text": "Total liability shall not exceed fees paid in prior twelve months.",
            "mentions": [],
            "keep_best": True,
            "responses": {
                "q1 liability cap": [
                    _hit(
                        doc_a,
                        chunk_id="liab1",
                        score=0.68,
                        title="Commercial Terms",
                        text="fees paid twelve months preceding claim liability",
                        categories=["payment"],
                    )
                ],
                "q2 indemnify": [
                    _hit(
                        doc_b,
                        chunk_id="liab2",
                        score=0.74,
                        title="Liability Policy",
                        text="limitation of liability fees paid twelve months",
                        categories=["liability"],
                    )
                ],
                "q3 insurance": [
                    _hit(
                        doc_b,
                        chunk_id="liab3",
                        score=0.50,
                        title="Liability Policy",
                        text="insurance coverage liability",
                        categories=["liability"],
                    )
                ],
            },
            "doc_ids": [doc_a, doc_b],
        },
    ]


async def _run_one(scenario: dict[str, Any]) -> dict[str, Any]:
    responses: dict[str, list[RetrievalHit]] = scenario["responses"]
    calls: list[str] = []

    async def _mock_attempt(client, *, query, **kwargs):
        calls.append(query)
        hits = list(responses.get(query) or [])
        return hits, {"query": query, "final_count": len(hits)}

    # Patch the binding used by obligation_retrieval (+ shadow attempt_fn).
    import review_agent.services.obligation_retrieval as obl_mod

    original = obl_mod.retrieve_hybrid_attempt
    obl_mod.retrieve_hybrid_attempt = _mock_attempt  # type: ignore[assignment]
    try:
        keep_best = bool(scenario.get("keep_best", True))
        cfg = _settings(obligation_retrieval_keep_best_fallback=keep_best)
        ob = ContractObligation(
            obligation_id=scenario["id"],
            section_id="1.0",
            text=scenario["text"],
            obligation_type=scenario.get("obligation_type") or "",
            explicit_policy_mentions=list(scenario.get("mentions") or []),
        )
        plan = ObligationRoutingPlan(
            obligation_id=scenario["id"],
            search_queries=list(scenario["queries"]),
            concepts=[scenario.get("obligation_type") or "general"],
            explicit_policy_mentions=list(scenario.get("mentions") or []),
            confidence=0.9,
            routing_source="llm",
        )
        match = CatalogMatchResult(
            obligation_id=scenario["id"],
            candidate_doc_ids=list(scenario["doc_ids"]),
            route_decision="compare",
            confidence=0.9,
        )
        bundle = await retrieve_for_obligation(
            AsyncMock(),
            obligation=ob,
            plan=plan,
            match=match,
            tenant_id="phase-c-l1-shadow",
            contract_type="nda",
            policy_type=None,
            settings=cfg,
            policy_catalog=[
                {
                    "document_id": doc_id,
                    "title": "fixture",
                    "categories": [],
                }
                for doc_id in scenario["doc_ids"]
            ],
        )
    finally:
        obl_mod.retrieve_hybrid_attempt = original  # type: ignore[assignment]

    meta = dict(bundle.retrieval_meta or {})
    return {
        "scenario_id": scenario["id"],
        "branch_hint": scenario["branch_hint"],
        "description": scenario["description"],
        "queries_planned": meta.get("queries_planned"),
        "queries_executed_primary": meta.get("queries_executed"),
        "mcp_attempt_calls": len(calls),
        "attempt_queries": calls,
        "ladder_early_exit": bool(meta.get("ladder_early_exit")),
        "exit_before_relevance": bool(meta.get("exit_before_relevance")),
        "ladder_early_exit_pre_relevance_empty": bool(
            meta.get("ladder_early_exit_pre_relevance_empty")
        ),
        "ladder_exit_raw_hit_count": meta.get("ladder_exit_raw_hit_count"),
        "ladder_exit_raw_max_score": meta.get("ladder_exit_raw_max_score"),
        "post_relevance_hit_count": meta.get("post_relevance_hit_count"),
        "post_relevance_max_score": meta.get("post_relevance_max_score"),
        "remaining_queries_skipped": meta.get("remaining_queries_skipped"),
        "shadow_ran": bool(meta.get("shadow_ran")),
        "shadow_queries_executed": meta.get("shadow_queries_executed"),
        "shadow_passes_relevance": bool(meta.get("shadow_passes_relevance")),
        "would_shadow_improve": bool(meta.get("would_shadow_improve")),
        "shadow_post_relevance_hit_count": meta.get("shadow_post_relevance_hit_count"),
        "primary_hit_count": len(bundle.policy_hits or []),
        "primary_hit_ids": [h.parent_chunk.chunk_id for h in (bundle.policy_hits or [])],
        "relevance_category_source": meta.get("relevance_category_source"),
        "obligation_relevance_general_fallback": bool(
            meta.get("obligation_relevance_general_fallback")
        ),
        "keep_best_fallback": keep_best,
    }


def _aggregate(rows: list[dict[str, Any]]) -> dict[str, Any]:
    n = len(rows)
    early = [r for r in rows if r["ladder_early_exit"]]
    empty = [r for r in rows if r["ladder_early_exit_pre_relevance_empty"]]
    improve = [r for r in rows if r["would_shadow_improve"]]
    shadow = [r for r in rows if r["shadow_ran"]]
    hints: dict[str, int] = {}
    for r in rows:
        if r["ladder_early_exit_pre_relevance_empty"] or (
            r["would_shadow_improve"] and r["exit_before_relevance"]
        ):
            hints["C1b"] = hints.get("C1b", 0) + 1
        elif r["branch_hint"] == "C3" and r["ladder_early_exit"] and r["would_shadow_improve"]:
            hints["C3"] = hints.get("C3", 0) + 1
        elif r["branch_hint"] == "C2" and not r["ladder_early_exit"]:
            hints["C2"] = hints.get("C2", 0) + 1
    return {
        "scenario_count": n,
        "ladder_early_exit_count": len(early),
        "ladder_early_exit_pre_relevance_empty_count": len(empty),
        "shadow_ran_count": len(shadow),
        "would_shadow_improve_count": len(improve),
        "empty_after_rel_rate": (len(empty) / n) if n else 0.0,
        "shadow_improve_rate_among_early_exit": (
            (len([r for r in early if r["would_shadow_improve"]]) / len(early)) if early else 0.0
        ),
        "branch_signal_counts": hints,
    }


def _recommend(agg: dict[str, Any], rows: list[dict[str, Any]]) -> dict[str, Any]:
    """C1 go/no-go recommendation from eng cohort only (not acceptance)."""
    empty_rate = float(agg["empty_after_rel_rate"])
    improve_among = float(agg["shadow_improve_rate_among_early_exit"])
    c3_shaped = any(
        r["scenario_id"] == "mention_family_miss_high_score" and r["would_shadow_improve"]
        for r in rows
    )
    if empty_rate >= 0.3 or (
        improve_among >= 0.4 and any(r["ladder_early_exit_pre_relevance_empty"] for r in rows)
    ):
        branch = "L2a_C1b"
        reason = "Empty-after-relevance / recoverable-after-shadow dominates eng cohort."
    elif c3_shaped and empty_rate < 0.3:
        branch = "L2b_C3"
        reason = "Mention/family miss with high raw score is recoverable; OBL-1a not dominant."
    elif any(r["scenario_id"] == "raw_floor_weak_no_early_exit" for r in rows) and empty_rate < 0.15:
        branch = "L2c_C2_only_if_not_obl1a"
        reason = "Raw floor path exercised; only pilot C2 if live cohort shows floor-dominant misses."
    elif improve_among < 0.15 and empty_rate < 0.15:
        branch = "STOP_measure_only"
        reason = "Little recoverable shadow signal on eng fixtures."
    else:
        branch = "L2a_C1b"
        reason = "Default when early-exit shadow recovers hits under exit-before-relevance."

    return {
        "recommended_next": branch,
        "reason": reason,
        "acceptance_eligible": False,
        "enable_l2_now": False,
        "counsel_required_for_claims": True,
    }


async def main() -> int:
    parser = argparse.ArgumentParser(description="Phase C L1 offline shadow cohort")
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=OUT_DEFAULT,
        help="Output directory for JSON + memo inputs",
    )
    args = parser.parse_args()
    out_dir: Path = args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)

    rows = [await _run_one(s) for s in _scenarios()]
    agg = _aggregate(rows)
    rec = _recommend(agg, rows)
    cfg = _settings()
    snap = build_runtime_settings_snapshot(cfg)
    payload = {
        "schema": "phase_c_l1_shadow_cohort_v1",
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "acceptance_eligible": False,
        "label_status": "engineering_seed",
        "retrieval_profile_label": resolve_retrieval_profile_label(cfg),
        "pinned": {
            "obligation_retrieval_keep_best_fallback": True,
            "obligation_retrieval_ladder_shadow_enabled": True,
            "obligation_retrieval_exit_after_relevance_enabled": False,
            "obligation_retrieval_family_coverage_exit_enabled": False,
            "obligation_retrieval_ladder_exit_min_score": None,
            "evidence_min_score": cfg.evidence_min_score,
            "evidence_min_hits": cfg.evidence_min_hits,
        },
        "runtime_settings_subset": {
            k: snap[k]
            for k in (
                "obligation_retrieval_adaptive_ladder",
                "obligation_retrieval_parallel_queries",
                "obligation_retrieval_max_queries",
                "obligation_retrieval_keep_best_fallback",
                "obligation_retrieval_section_hit_reuse",
                "obligation_retrieval_skip_resolved_sections",
                "obligation_retrieval_ladder_shadow_enabled",
                "obligation_retrieval_exit_after_relevance_enabled",
                "obligation_retrieval_family_coverage_exit_enabled",
                "obligation_retrieval_ladder_exit_min_score_set",
                "obligation_retrieval_ladder_exit_min_score",
                "evidence_min_score",
                "evidence_min_hits",
                "retrieval_profile_label",
                "ipc3_boilerplate_substantive_override_enabled",
            )
            if k in snap
        },
        "aggregate": agg,
        "recommendation": rec,
        "scenarios": rows,
    }

    out_json = out_dir / "PHASE_C_L1_SHADOW_COHORT.json"
    out_json.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(json.dumps({"wrote": str(out_json), **agg, **rec}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
