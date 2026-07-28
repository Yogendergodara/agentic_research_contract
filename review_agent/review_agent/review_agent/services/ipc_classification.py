"""Classify IPC findings by root cause for report honesty (Phase COV-4)."""

from __future__ import annotations

from typing import Any, Literal

IpcReasonClass = Literal[
    "catalog_gap",
    "routing_skip",
    "retrieval_weak",
    "boilerplate",
    "compare_failed",
    "unknown",
]

_CATALOG_GAP_REASONS = frozenset(
    {
        "no_policy",
        "catalog_gap",
        "no_invented_policies",
        # Structured values emitted by routing_validation and compare nodes
        # that previously fell through to rationale string matching:
        "no_policy_coverage",
        "tenant_doc_missing",
    }
)

_ROUTING_SKIP_REASONS = frozenset(
    {
        "low_routing_confidence",
        "low_routing_strict_no_candidate_hits",
        "routing_or_skip",
        "incompatible_policy_family",
        # Structured values that previously fell through to rationale string matching:
        "off_topic",
        "low_confidence_skip",
        "unused_policy_term",
        "boilerplate_obligation",
    }
)

_RETRIEVAL_WEAK_REASONS = frozenset(
    {
        "low_relevance_score",
        "low_concept_overlap",
        "insufficient_evidence",
        "insufficient_hits",
        "insufficient_hits_after_expand",
        # Phase 2 RS-12 / RS-12b — MCP/expand failures surfaced as honest IPC
        "retrieval_error",
        "expand_error",
        # Phase 3 RS-13 — expand wanted but evidence_expand_max_rounds=0
        "expand_budget_exhausted",
        # Step2 E3 — skipped hopeless expand (no paid retrieval)
        "expand_skip_hopeless",
    }
)

_BOILERPLATE_REASONS = frozenset({"boilerplate"})

_CATALOG_GAP_MARKERS = (
    "no policy text",
    "does not explicitly",
    "does not address",
    "does not specify",
    "does not cover",
    "not covered by",
    "lacks specific",
    "no matching policy",
    "no playbook",
)


def _evidence_reason_from_audit(audit: dict[str, Any] | None) -> str:
    if not isinstance(audit, dict):
        return ""
    evidence = audit.get("evidence")
    if isinstance(evidence, dict):
        return str(evidence.get("reason") or "").strip()
    return str(audit.get("evidence_reason") or "").strip()


def classify_ipc_reason_class(
    *,
    gap_type: str | None = None,
    source: str | None = None,
    rationale: str | None = None,
    routing_audit: dict[str, Any] | None = None,
    review_outcome: str | None = None,
) -> IpcReasonClass:
    """Map IPC finding metadata to a triage bucket."""
    gt = str(gap_type or "").strip()
    src = str(source or "").strip()
    if gt == "compare_failed" or src == "section_compare_failed":
        return "compare_failed"
    if review_outcome == "catalog_gap" or gt == "no_policy":
        return "catalog_gap"

    evidence_reason = _evidence_reason_from_audit(routing_audit)
    if evidence_reason in _BOILERPLATE_REASONS:
        return "boilerplate"
    if evidence_reason in _ROUTING_SKIP_REASONS:
        return "routing_skip"
    if evidence_reason in _RETRIEVAL_WEAK_REASONS:
        return "retrieval_weak"
    if evidence_reason in _CATALOG_GAP_REASONS:
        return "catalog_gap"

    rationale_lower = (rationale or "").lower()
    if any(marker in rationale_lower for marker in _CATALOG_GAP_MARKERS):
        return "catalog_gap"
    if "off-topic" in rationale_lower or "incompatible" in rationale_lower:
        return "routing_skip"
    if "compare failed" in rationale_lower or "rate limit" in rationale_lower:
        return "compare_failed"
    if "insufficient" in rationale_lower and "hit" in rationale_lower:
        return "retrieval_weak"
    if gt == "coverage_gate_ipc":
        return "routing_skip"
    # evidence_reason already checked against known sets above. obligation_ipc with
    # an unknown evidence_reason correctly falls through to "unknown".
    return "unknown"


def apply_ipc_reason_metadata(metadata: dict[str, Any]) -> dict[str, Any]:
    """Enrich metadata with ipc_reason_class and review_outcome when applicable."""
    meta = dict(metadata or {})
    if meta.get("ipc_reason_class"):
        return meta
    ipc_class = classify_ipc_reason_class(
        gap_type=str(meta.get("gap_type") or ""),
        source=str(meta.get("source") or ""),
        rationale=str(meta.get("rationale") or ""),
        routing_audit=meta.get("routing_audit") if isinstance(meta.get("routing_audit"), dict) else None,
        review_outcome=str(meta.get("review_outcome") or ""),
    )
    meta["ipc_reason_class"] = ipc_class
    if ipc_class == "catalog_gap" and meta.get("review_outcome") not in ("catalog_gap", "boilerplate"):
        meta["review_outcome"] = "catalog_gap"
    elif ipc_class == "routing_skip" and not meta.get("review_outcome"):
        meta["review_outcome"] = "routing_skip"
    elif ipc_class == "retrieval_weak" and not meta.get("review_outcome"):
        meta["review_outcome"] = "retrieval_weak"
    return meta
