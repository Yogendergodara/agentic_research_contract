"""PII-safe evidence IPC funnel samples (Q-SF / Task 4 diagnose)."""

from __future__ import annotations

import hashlib
from typing import Any

from review_agent.schemas.evidence_sufficiency import EvidenceSufficiencyResult
from review_agent.schemas.obligation_retrieval import ObligationRetrievalBundle

# Reasons that drove SF all-INC / zero-compare in timed dual smoke.
_FUNNEL_REASONS = frozenset(
    {
        "insufficient_hits",
        "insufficient_hits_after_expand",
        "low_routing_confidence",
        "low_relevance_score",
    }
)


def query_fingerprint(query: str) -> dict[str, Any]:
    """Stable query identity without storing raw contract/policy text."""
    norm = " ".join((query or "").lower().split())
    if not norm:
        return {"query_chars": 0, "query_tokens": 0, "query_sha12": ""}
    return {
        "query_chars": len(norm),
        "query_tokens": len(norm.split()),
        "query_sha12": hashlib.sha256(norm.encode("utf-8")).hexdigest()[:12],
    }


def build_evidence_ipc_funnel_samples(
    evidence: dict[str, EvidenceSufficiencyResult],
    bundles: dict[str, ObligationRetrievalBundle],
    *,
    max_samples: int = 12,
) -> list[dict[str, Any]]:
    """Top IPC samples for diagnose — no raw queries or hit text."""
    rows: list[dict[str, Any]] = []
    for obligation_id, result in evidence.items():
        if result.decision != "ipc":
            continue
        reason = (result.reason or "").strip()
        if reason not in _FUNNEL_REASONS:
            continue
        bundle = bundles.get(obligation_id)
        queries = list(bundle.queries_used) if bundle is not None else []
        primary = queries[0] if queries else ""
        fp = query_fingerprint(primary)
        concept_preview = [
            str(c).strip().lower()[:32]
            for c in (list(bundle.concepts) if bundle is not None else [])[:3]
            if str(c).strip()
        ]
        rows.append(
            {
                "obligation_id": obligation_id[:64],
                "section_id": (bundle.section_id if bundle is not None else "")[:80],
                "reason": reason,
                "hit_count": int(result.hit_count),
                "max_relevance_score": round(float(result.max_relevance_score), 4),
                "routing_confidence": round(float(result.routing_confidence), 4),
                "concept_overlap_score": round(float(result.concept_overlap_score), 4),
                "candidate_doc_count": len(bundle.candidate_doc_ids) if bundle else 0,
                "queries_used_count": len(queries),
                "skipped_reason": (bundle.skipped_reason if bundle else None),
                "concept_preview": concept_preview,
                **fp,
            }
        )

    # Prefer insufficient_hits first, then lowest hit_count / score.
    def _sort_key(row: dict[str, Any]) -> tuple:
        reason = str(row.get("reason") or "")
        pri = 0 if reason.startswith("insufficient") else 1
        return (pri, int(row.get("hit_count") or 0), float(row.get("max_relevance_score") or 0.0))

    rows.sort(key=_sort_key)
    return rows[: max(0, int(max_samples))]
