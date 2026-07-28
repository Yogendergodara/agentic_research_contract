#!/usr/bin/env python3
"""Run deterministic, retrieval-only evaluation against Document MCP (Phase A hardened)."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import UUID

REVIEW_ROOT = Path(__file__).resolve().parents[1]
LEGAL_ROOT = REVIEW_ROOT.parents[1]
for path in (REVIEW_ROOT, LEGAL_ROOT / "document_core"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from document_core.schemas.chunk import DocumentKind, SearchRequest  # noqa: E402
from document_core.schemas.policy_catalog import CatalogSearchRequest  # noqa: E402
from document_core.services.category_expansion import expand_categories  # noqa: E402
from review_agent.clients.document_client import DocumentMCPClient  # noqa: E402
from review_agent.services.legal_golden_runner import document_mcp_base_url_from_env  # noqa: E402
from review_agent.services.retrieval_golden_eval import (  # noqa: E402
    SCORER_VERSION,
    RetrievalCaseScore,
    RetrievalGoldenCase,
    assert_acceptance_label_guards,
    build_retrieval_scorecard,
    canonical_json_hash,
    load_retrieval_golden,
    score_ranked_documents,
)


def _file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else ""


def _git_sha() -> str:
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "HEAD"],
            cwd=str(LEGAL_ROOT),
            stderr=subprocess.DEVNULL,
            text=True,
        ).strip()
    except Exception:  # noqa: BLE001
        return ""


def _safe_runtime_manifest(
    golden_path: Path,
    payload: dict[str, Any],
    *,
    expected_index_generation: int | None,
    allow_unpinned: bool,
) -> dict[str, Any]:
    lock_candidates = (
        LEGAL_ROOT / "uv.lock",
        LEGAL_ROOT / "requirements.txt",
        REVIEW_ROOT / "pyproject.toml",
    )
    lock_hashes = {
        str(path.relative_to(LEGAL_ROOT)): _file_hash(path)
        for path in lock_candidates
        if path.is_file()
    }
    return {
        "run_id": f"retrieval-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}",
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "git_sha": _git_sha(),
        "dependency_hashes": lock_hashes,
        "golden_path": str(golden_path),
        "golden_sha256": _file_hash(golden_path),
        "golden_schema_version": payload.get("schema_version"),
        "label_status": payload.get("label_status"),
        "scorer_version": SCORER_VERSION,
        "document_mcp_url": document_mcp_base_url_from_env(),
        "expected_index_generation": expected_index_generation,
        "pin_mode": "fail_closed" if expected_index_generation is not None else "unpinned_engineering",
        "allow_unpinned": allow_unpinned,
        "resolved_settings": {
            "endpoint_mode": "fixture_per_query",
            "top_k_denominator": "case.top_k",
            "random_seed": 1234,
            **_phase_b_runtime_settings(),
        },
    }


def _phase_b_runtime_settings() -> dict[str, Any]:
    from review_agent.config import build_runtime_settings_snapshot

    snap = build_runtime_settings_snapshot()
    keys = (
        "retrieval_meaning_first_enabled",
        "retrieval_category_hard_filter",
        "retrieval_scope_fallback_on_category_miss",
        "retrieval_category_filter_fallback",
        "retrieval_use_categories_expanded",
        "retrieval_skip_hard_filter_for_general",
        "retrieval_compact_concept_query_enabled",
        "retrieval_meaning_first_keeps_category_filter",
        "retrieval_dynamic_fusion_enabled",
        "reranker_fusion_retrieval_weight",
        "compare_hit_allow_primary_fallback",
        "sr01_retrieval_opt_out",
        "sr01_bootstrap_applied",
        "retrieval_profile_label",
        # Phase C L0/L1 obligation knobs (pinned in eval manifests).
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
        "ipc3_boilerplate_substantive_override_enabled",
    )
    return {k: snap[k] for k in keys if k in snap}


def _resolve_categories(case: RetrievalGoldenCase) -> list[str]:
    cats = list(case.requested_categories)
    if case.use_categories_expanded:
        cats = expand_categories(cats, enabled=True)
    return cats


async def _execute_case(
    client: DocumentMCPClient,
    case: RetrievalGoldenCase,
    *,
    expected_index_generation: int,
) -> tuple[list[str], list[float], dict[str, Any]]:
    candidate_ids = [UUID(value) for value in case.candidate_document_ids]
    meta: dict[str, Any] = {
        "expected_index_generation": expected_index_generation,
        "endpoint": case.endpoint,
    }
    if case.endpoint == "search_policy_catalog":
        hits = await client.search_policy_catalog(
            CatalogSearchRequest(
                tenant_id=case.tenant_id,
                query=case.query_text,
                top_k=case.top_k,
                document_ids=candidate_ids or None,
                expected_index_generation=expected_index_generation,
            )
        )
        ranked_ids = [str(hit.document_id) for hit in hits]
        ranked_scores = [float(hit.score) for hit in hits]
        generations = [expected_index_generation for _ in hits]
    elif case.endpoint == "list_policy_ids_by_categories":
        categories = _resolve_categories(case)
        doc_ids = await client.list_policy_ids_by_categories(
            case.tenant_id,
            categories,
            expected_index_generation=expected_index_generation,
        )
        ranked_ids = [str(doc_id) for doc_id in doc_ids][: case.top_k]
        ranked_scores = [1.0 for _ in ranked_ids]
        generations = [expected_index_generation for _ in ranked_ids]
        meta["requested_categories"] = categories
        meta["use_categories_expanded"] = case.use_categories_expanded
    elif case.endpoint == "search_policy_by_categories":
        categories = _resolve_categories(case)
        hits = await client.search_policy_by_categories(
            SearchRequest(
                tenant_id=case.tenant_id,
                query=case.query_text,
                document_ids=candidate_ids or None,
                kind=DocumentKind.POLICY,
                top_k=case.top_k,
                expected_index_generation=expected_index_generation,
                metadata={"categories": categories},
            ),
            categories=categories,
        )
        ranked_ids = [str(hit.parent_chunk.document_id) for hit in hits]
        ranked_scores = [float(hit.score) for hit in hits]
        generations = []
        for hit in hits:
            gen = None
            chunk_meta = getattr(hit.parent_chunk, "metadata", None) or {}
            if isinstance(chunk_meta, dict):
                gen = chunk_meta.get("index_generation")
            generations.append(gen if gen is not None else expected_index_generation)
        meta["requested_categories"] = categories
        meta["use_categories_expanded"] = case.use_categories_expanded
    else:
        hits = await client.search_policy(
            SearchRequest(
                tenant_id=case.tenant_id,
                query=case.query_text,
                document_ids=candidate_ids or None,
                kind=DocumentKind.POLICY,
                top_k=case.top_k,
                expected_index_generation=expected_index_generation,
            )
        )
        ranked_ids = [str(hit.parent_chunk.document_id) for hit in hits]
        ranked_scores = [float(hit.score) for hit in hits]
        generations = []
        for hit in hits:
            gen = None
            chunk_meta = getattr(hit.parent_chunk, "metadata", None) or {}
            if isinstance(chunk_meta, dict):
                gen = chunk_meta.get("index_generation")
            generations.append(gen if gen is not None else expected_index_generation)

    foreign = [
        gen
        for gen in generations
        if gen is not None and int(gen) != int(expected_index_generation)
    ]
    if foreign:
        raise RuntimeError(
            f"{case.query_id}: mixed-generation hits rejected "
            f"(expected={expected_index_generation}, saw={sorted(set(foreign))})"
        )
    meta["observed_generations"] = generations
    return ranked_ids, ranked_scores, meta


async def _run(args: argparse.Namespace) -> int:
    from review_agent.config import get_settings
    from review_agent.services.section_query_builder import assert_phase_b_eval_arm_safe

    # Phase B — refuse contaminated compact+MF arms before scoring.
    assert_phase_b_eval_arm_safe(get_settings())

    payload, cases = load_retrieval_golden(args.golden)
    if payload.get("label_status") != "counsel_approved" and not args.allow_unapproved:
        raise RuntimeError(
            "retrieval golden is not counsel_approved; use --allow-unapproved only for "
            "an explicitly non-acceptance engineering baseline"
        )

    if args.expected_index_generation is None and not args.allow_unpinned:
        raise RuntimeError(
            "Phase A harness requires --expected-index-generation (fail-closed). "
            "Pass --allow-unpinned only for explicitly non-acceptance engineering runs."
        )

    if args.enforce_acceptance_labels:
        assert_acceptance_label_guards(cases)

    pin = args.expected_index_generation
    # Engineering unpinned path still must bind a concrete sentinel for request shape:
    # callers should prefer an explicit pin. When allow_unpinned, use -1 marker forbidden
    # by store — instead require caller to pass generation even for engineering.
    if pin is None:
        raise RuntimeError("internal: expected_index_generation missing after guard")

    manifest = _safe_runtime_manifest(
        args.golden,
        payload,
        expected_index_generation=pin,
        allow_unpinned=bool(args.allow_unpinned),
    )
    scores: list[RetrievalCaseScore] = []
    query_artifacts: list[dict[str, Any]] = []
    client = DocumentMCPClient(document_mcp_base_url_from_env())
    try:
        health = await client.health()
        manifest["document_mcp"] = {
            "version": health.get("version"),
            "build_id": health.get("build_id"),
            "capabilities": health.get("capabilities") or [],
        }
        for case in cases:
            started = time.perf_counter()
            ranked_ids, ranked_scores, lane_meta = await _execute_case(
                client,
                case,
                expected_index_generation=pin,
            )
            latency_ms = round((time.perf_counter() - started) * 1000, 3)
            score = score_ranked_documents(case, ranked_ids)
            scores.append(score)
            query_artifacts.append(
                {
                    "query_id": case.query_id,
                    "tenant_id": case.tenant_id,
                    "endpoint": case.endpoint,
                    "query_sha256": hashlib.sha256(case.query_text.encode("utf-8")).hexdigest(),
                    "ranked_document_ids": list(score.ranked_document_ids),
                    "ranked_scores": ranked_scores[: len(score.ranked_document_ids)],
                    "latency_ms": latency_ms,
                    "lane": lane_meta,
                    "score": {
                        "recall_at_k": score.recall_at_k,
                        "reciprocal_rank": score.reciprocal_rank,
                        "off_topic_rate": score.off_topic_rate,
                        "forbidden_rate": score.forbidden_rate,
                        "not_allowed_rate": score.not_allowed_rate,
                        "forbidden_hits": list(score.forbidden_hits),
                    },
                }
            )
    finally:
        await client.aclose()

    scorecard = build_retrieval_scorecard(scores, seed=1234)
    manifest["manifest_hash"] = canonical_json_hash(manifest)
    acceptance_eligible = (
        payload.get("label_status") == "counsel_approved"
        and not args.allow_unapproved
        and not args.allow_unpinned
        and args.expected_index_generation is not None
    )
    artifact = {
        "manifest": manifest,
        "scorecard": scorecard,
        "queries": query_artifacts,
        "acceptance_eligible": acceptance_eligible,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    temporary = args.output.with_suffix(args.output.suffix + ".tmp")
    temporary.write_text(json.dumps(artifact, indent=2), encoding="utf-8")
    temporary.replace(args.output)
    print(json.dumps({"output": str(args.output), "scorecard": scorecard}, indent=2))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--golden",
        type=Path,
        default=REVIEW_ROOT / "tests" / "fixtures" / "retrieval_golden_v1.json",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=LEGAL_ROOT / "temp_java_sync" / "outputs" / "p0_retrieval_baseline.json",
    )
    parser.add_argument(
        "--expected-index-generation",
        type=int,
        default=None,
        help="Pinned generation for dense+catalog+category lanes (required unless --allow-unpinned).",
    )
    parser.add_argument(
        "--allow-unapproved",
        action="store_true",
        help="Produce a clearly non-acceptance engineering baseline.",
    )
    parser.add_argument(
        "--allow-unpinned",
        action="store_true",
        help="Deprecated escape hatch; still requires --expected-index-generation for request binding.",
    )
    parser.add_argument(
        "--enforce-acceptance-labels",
        action="store_true",
        help="Reject singleton allowed==expected unless single_truth=true.",
    )
    args = parser.parse_args()
    # Keep allow_unpinned from disabling the pin requirement: Phase A always pins.
    if args.expected_index_generation is None:
        # For backward-compatible local debugging only when explicitly unpinned AND unapproved.
        if not (args.allow_unpinned and args.allow_unapproved):
            pass  # _run will fail closed
    return asyncio.run(_run(args))


if __name__ == "__main__":
    raise SystemExit(main())
