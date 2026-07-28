from __future__ import annotations

import json

import pytest

from review_agent.services.retrieval_golden_eval import (
    RetrievalGoldenCase,
    assert_acceptance_label_guards,
    bootstrap_mean_ci,
    build_retrieval_scorecard,
    load_retrieval_golden,
    score_ranked_documents,
)


def _case(**updates) -> RetrievalGoldenCase:
    values = {
        "query_id": "q1",
        "tenant_id": "tenant-a",
        "query_text": "incident notification",
        "expected_document_ids": frozenset({"expected"}),
        "allowed_document_ids": frozenset({"expected", "acceptable"}),
        "forbidden_document_ids": frozenset({"forbidden"}),
    }
    values.update(updates)
    return RetrievalGoldenCase(**values)


def test_score_ranked_documents_deduplicates_and_scores() -> None:
    score = score_ranked_documents(
        _case(),
        ["acceptable", "expected", "expected", "forbidden", "unknown"],
    )

    assert score.ranked_document_ids == (
        "acceptable",
        "expected",
        "forbidden",
        "unknown",
    )
    assert score.recall_at_k == 1.0
    assert score.reciprocal_rank == 0.5
    assert score.off_topic_count == 2
    # Phase A: denominator is always top_k (default 10) → 2/10
    assert score.off_topic_rate == 0.2
    assert score.not_allowed_rate == 0.2
    assert score.forbidden_rate == 0.1
    assert score.forbidden_hits == ("forbidden",)


def test_score_empty_results_is_zero_without_division_error() -> None:
    score = score_ranked_documents(_case(), [])

    assert score.recall_at_k == 0.0
    assert score.reciprocal_rank == 0.0
    assert score.off_topic_rate == 0.0


def test_load_rejects_overlapping_labels(tmp_path) -> None:
    path = tmp_path / "golden.json"
    path.write_text(
        json.dumps(
            {
                "schema_version": "1.0",
                "queries": [
                    {
                        "query_id": "q1",
                        "tenant_id": "tenant-a",
                        "query_text": "query",
                        "expected_document_ids": ["doc"],
                        "allowed_document_ids": ["doc"],
                        "forbidden_document_ids": ["doc"],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="overlap"):
        load_retrieval_golden(path)


def test_bootstrap_is_reproducible() -> None:
    first = bootstrap_mean_ci([0.0, 0.5, 1.0], seed=9, samples=100)
    second = bootstrap_mean_ci([0.0, 0.5, 1.0], seed=9, samples=100)

    assert first == second


def test_scorecard_reports_micro_macro_and_tenant_guards() -> None:
    scores = [
        score_ranked_documents(_case(query_id="a", tenant_id="tenant-a"), ["expected"]),
        score_ranked_documents(_case(query_id="b", tenant_id="tenant-b"), ["forbidden"]),
    ]

    scorecard = build_retrieval_scorecard(scores)

    assert scorecard["micro"]["query_count"] == 2
    assert scorecard["micro"]["recall_at_10"] == 0.5
    assert scorecard["macro_tenant"]["tenant_count"] == 2
    assert scorecard["per_tenant"]["tenant-a"]["recall_at_10"] == 1.0
    assert scorecard["per_tenant"]["tenant-b"]["forbidden_hit_count"] == 1
    assert "forbidden_at_10_rate" in scorecard["micro"]
    assert "not_allowed_at_10_rate" in scorecard["micro"]


def test_acceptance_label_guard_rejects_singleton_without_flag() -> None:
    cases = [
        _case(
            allowed_document_ids=frozenset({"expected"}),
            expected_document_ids=frozenset({"expected"}),
            single_truth=False,
        )
    ]
    with pytest.raises(ValueError, match="single_truth"):
        assert_acceptance_label_guards(cases)


def test_category_endpoint_requires_requested_categories(tmp_path) -> None:
    path = tmp_path / "golden.json"
    path.write_text(
        json.dumps(
            {
                "schema_version": "1.0",
                "queries": [
                    {
                        "query_id": "q1",
                        "tenant_id": "tenant-a",
                        "query_text": "payment fees",
                        "endpoint": "search_policy_by_categories",
                        "expected_document_ids": ["doc"],
                        "allowed_document_ids": ["doc"],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="requested_categories"):
        load_retrieval_golden(path)
