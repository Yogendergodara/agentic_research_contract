"""Deterministic retrieval-only golden evaluation (P0 / Phase A harness).

No LLM calls. Scores ranked document identifiers against counsel-owned labels.
"""

from __future__ import annotations

import hashlib
import json
import math
import random
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Iterable


SCORER_VERSION = "retrieval_eval_v2"

SUPPORTED_ENDPOINTS = frozenset(
    {
        "search_policy",
        "search_policy_catalog",
        "search_policy_by_categories",
        "list_policy_ids_by_categories",
    }
)


@dataclass(frozen=True)
class RetrievalGoldenCase:
    query_id: str
    tenant_id: str
    query_text: str
    expected_document_ids: frozenset[str]
    allowed_document_ids: frozenset[str]
    forbidden_document_ids: frozenset[str]
    endpoint: str = "search_policy"
    top_k: int = 10
    candidate_document_ids: tuple[str, ...] = ()
    query_source_ref: str = ""
    requested_categories: tuple[str, ...] = ()
    single_truth: bool = False
    use_categories_expanded: bool = False


@dataclass(frozen=True)
class RetrievalCaseScore:
    query_id: str
    tenant_id: str
    ranked_document_ids: tuple[str, ...]
    recall_at_k: float
    reciprocal_rank: float
    off_topic_count: int
    off_topic_rate: float
    forbidden_hits: tuple[str, ...]
    unknown_hits: tuple[str, ...]
    forbidden_rate: float
    not_allowed_rate: float
    denominator: int


def canonical_json_hash(value: Any) -> str:
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def load_retrieval_golden(path: Path) -> tuple[dict[str, Any], list[RetrievalGoldenCase]]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if str(payload.get("schema_version") or "") != "1.0":
        raise ValueError("unsupported retrieval golden schema_version")
    raw_cases = payload.get("queries")
    if not isinstance(raw_cases, list) or not raw_cases:
        raise ValueError("retrieval golden must contain at least one query")

    seen: set[str] = set()
    cases: list[RetrievalGoldenCase] = []
    for raw in raw_cases:
        query_id = str(raw.get("query_id") or "").strip()
        tenant_id = str(raw.get("tenant_id") or "").strip()
        query_text = str(raw.get("query_text") or "").strip()
        expected = frozenset(str(v) for v in (raw.get("expected_document_ids") or []))
        allowed = frozenset(str(v) for v in (raw.get("allowed_document_ids") or []))
        forbidden = frozenset(str(v) for v in (raw.get("forbidden_document_ids") or []))
        if not query_id or query_id in seen:
            raise ValueError(f"missing or duplicate query_id: {query_id!r}")
        if not tenant_id or not query_text or not expected:
            raise ValueError(f"{query_id}: tenant_id, query_text and expected_document_ids are required")
        if not allowed:
            allowed = expected
        if not expected.issubset(allowed):
            raise ValueError(f"{query_id}: expected_document_ids must be allowed")
        if allowed & forbidden:
            raise ValueError(f"{query_id}: allowed and forbidden labels overlap")
        endpoint = str(raw.get("endpoint") or "search_policy")
        if endpoint not in SUPPORTED_ENDPOINTS:
            raise ValueError(f"{query_id}: unsupported endpoint {endpoint!r}")
        top_k = int(raw.get("top_k") or 10)
        if top_k < 1 or top_k > 50:
            raise ValueError(f"{query_id}: top_k must be in [1, 50]")
        requested_categories = tuple(
            str(v).strip() for v in (raw.get("requested_categories") or []) if str(v).strip()
        )
        if endpoint in {"search_policy_by_categories", "list_policy_ids_by_categories"}:
            if not requested_categories:
                raise ValueError(f"{query_id}: requested_categories required for {endpoint}")
        single_truth = bool(raw.get("single_truth") or False)
        if allowed == expected and len(allowed) == 1 and not single_truth:
            # Soft warn via explicit field — acceptance runners may reject later.
            pass
        seen.add(query_id)
        cases.append(
            RetrievalGoldenCase(
                query_id=query_id,
                tenant_id=tenant_id,
                query_text=query_text,
                expected_document_ids=expected,
                allowed_document_ids=allowed,
                forbidden_document_ids=forbidden,
                endpoint=endpoint,
                top_k=top_k,
                candidate_document_ids=tuple(
                    str(v) for v in (raw.get("candidate_document_ids") or [])
                ),
                query_source_ref=str(raw.get("query_source_ref") or ""),
                requested_categories=requested_categories,
                single_truth=single_truth,
                use_categories_expanded=bool(raw.get("use_categories_expanded") or False),
            )
        )
    return payload, cases


def score_ranked_documents(
    case: RetrievalGoldenCase,
    ranked_document_ids: Iterable[str],
) -> RetrievalCaseScore:
    ranked = tuple(dict.fromkeys(str(doc_id) for doc_id in ranked_document_ids))[: case.top_k]
    relevant = [doc_id for doc_id in ranked if doc_id in case.expected_document_ids]
    recall = len(set(relevant)) / len(case.expected_document_ids)
    first_rank = next(
        (index for index, doc_id in enumerate(ranked, start=1) if doc_id in case.expected_document_ids),
        None,
    )
    reciprocal_rank = 1.0 / first_rank if first_rank else 0.0
    forbidden_hits = tuple(doc_id for doc_id in ranked if doc_id in case.forbidden_document_ids)
    unknown_hits = tuple(doc_id for doc_id in ranked if doc_id not in case.allowed_document_ids)
    # Phase A: denominator is always top_k so empty vs partial rankings stay comparable.
    denominator = case.top_k
    off_topic_count = len(unknown_hits)
    not_allowed_rate = off_topic_count / denominator
    forbidden_rate = len(forbidden_hits) / denominator
    return RetrievalCaseScore(
        query_id=case.query_id,
        tenant_id=case.tenant_id,
        ranked_document_ids=ranked,
        recall_at_k=round(recall, 6),
        reciprocal_rank=round(reciprocal_rank, 6),
        off_topic_count=off_topic_count,
        # Backward-compatible alias = not-allowed rate (pp of top_k).
        off_topic_rate=round(not_allowed_rate, 6),
        forbidden_hits=forbidden_hits,
        unknown_hits=unknown_hits,
        forbidden_rate=round(forbidden_rate, 6),
        not_allowed_rate=round(not_allowed_rate, 6),
        denominator=denominator,
    )


def assert_acceptance_label_guards(cases: list[RetrievalGoldenCase]) -> None:
    """Reject singleton allowed==expected unless counsel marked single_truth."""
    bad = [
        case.query_id
        for case in cases
        if (
            case.allowed_document_ids == case.expected_document_ids
            and len(case.allowed_document_ids) == 1
            and not case.single_truth
        )
    ]
    if bad:
        raise ValueError(
            "acceptance forbids singleton allowed==expected without single_truth=true: "
            + ", ".join(bad[:12])
        )


def _mean(values: Iterable[float]) -> float:
    items = list(values)
    return sum(items) / len(items) if items else 0.0


def _percentile(sorted_values: list[float], percentile: float) -> float:
    if not sorted_values:
        return 0.0
    position = (len(sorted_values) - 1) * percentile
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return sorted_values[lower]
    weight = position - lower
    return sorted_values[lower] * (1 - weight) + sorted_values[upper] * weight


def bootstrap_mean_ci(
    values: list[float],
    *,
    seed: int = 1234,
    samples: int = 2000,
) -> dict[str, float]:
    if not values:
        return {"low": 0.0, "high": 0.0}
    if len(values) == 1:
        value = round(values[0], 6)
        return {"low": value, "high": value}
    rng = random.Random(seed)
    means = sorted(
        _mean(values[rng.randrange(len(values))] for _ in values)
        for _ in range(samples)
    )
    return {
        "low": round(_percentile(means, 0.025), 6),
        "high": round(_percentile(means, 0.975), 6),
    }


def build_retrieval_scorecard(
    scores: list[RetrievalCaseScore],
    *,
    seed: int = 1234,
) -> dict[str, Any]:
    if not scores:
        raise ValueError("at least one retrieval score is required")

    def aggregate(rows: list[RetrievalCaseScore]) -> dict[str, Any]:
        recalls = [row.recall_at_k for row in rows]
        reciprocal_ranks = [row.reciprocal_rank for row in rows]
        off_topic_rates = [row.off_topic_rate for row in rows]
        forbidden_rates = [row.forbidden_rate for row in rows]
        not_allowed_rates = [row.not_allowed_rate for row in rows]
        return {
            "query_count": len(rows),
            "recall_at_10": round(_mean(recalls), 6),
            "mrr_at_10": round(_mean(reciprocal_ranks), 6),
            "off_topic_at_10_rate": round(_mean(off_topic_rates), 6),
            "forbidden_at_10_rate": round(_mean(forbidden_rates), 6),
            "not_allowed_at_10_rate": round(_mean(not_allowed_rates), 6),
            "forbidden_hit_count": sum(len(row.forbidden_hits) for row in rows),
            "recall_at_10_ci95": bootstrap_mean_ci(recalls, seed=seed),
            "mrr_at_10_ci95": bootstrap_mean_ci(reciprocal_ranks, seed=seed + 1),
            "off_topic_at_10_rate_ci95": bootstrap_mean_ci(
                off_topic_rates, seed=seed + 2
            ),
        }

    tenants = sorted({score.tenant_id for score in scores})
    per_tenant = {
        tenant: aggregate([score for score in scores if score.tenant_id == tenant])
        for tenant in tenants
    }
    tenant_aggregates = list(per_tenant.values())
    macro = {
        "tenant_count": len(tenant_aggregates),
        "recall_at_10": round(_mean(row["recall_at_10"] for row in tenant_aggregates), 6),
        "mrr_at_10": round(_mean(row["mrr_at_10"] for row in tenant_aggregates), 6),
        "off_topic_at_10_rate": round(
            _mean(row["off_topic_at_10_rate"] for row in tenant_aggregates), 6
        ),
        "forbidden_at_10_rate": round(
            _mean(row["forbidden_at_10_rate"] for row in tenant_aggregates), 6
        ),
        "not_allowed_at_10_rate": round(
            _mean(row["not_allowed_at_10_rate"] for row in tenant_aggregates), 6
        ),
    }
    return {
        "scorer_version": SCORER_VERSION,
        "micro": aggregate(scores),
        "macro_tenant": macro,
        "per_tenant": per_tenant,
        "cases": [asdict(score) for score in scores],
    }
