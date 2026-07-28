"""IPC volume split helpers (B0) — boilerplate vs missing-policy vs other."""

from __future__ import annotations

from typing import Any, Literal

from review_agent.services.obligation_boilerplate import infer_boilerplate_title_token
from review_agent.services.section_omit_reason import legal_materiality_for_title

IpcSplitBucket = Literal[
    "boilerplate_related",
    "missing_policy",
    "retrieval_weak",
    "routing_skip",
    "other",
]


def _evidence_reason(meta: dict[str, Any]) -> str:
    audit = meta.get("routing_audit")
    if isinstance(audit, dict):
        evidence = audit.get("evidence")
        if isinstance(evidence, dict):
            nested = str(evidence.get("reason") or "").strip()
            if nested:
                return nested
        return str(audit.get("evidence_reason") or "").strip()
    return str(meta.get("evidence_reason") or "").strip()


def classify_ipc_finding_split(
    finding: dict[str, Any],
    *,
    section_title: str = "",
    omit_reason: str = "",
) -> IpcSplitBucket:
    """Split IPC dumps so skip-compare + obligation_ipc is not double-counted (DA-4)."""
    meta = finding.get("metadata") if isinstance(finding.get("metadata"), dict) else {}
    source = str(meta.get("source") or "")
    title = section_title or str(finding.get("dimension_label") or "")
    materiality = legal_materiality_for_title(title)
    token = infer_boilerplate_title_token(title)
    omit = (omit_reason or "").strip()

    if (
        omit in {"boilerplate_hard_skip", "boilerplate_soft_pending_counsel"}
        or materiality in {"hard", "soft"}
        or token
        and source == "obligation_ipc"
        and materiality in {"hard", "soft"}
    ):
        if materiality in {"hard", "soft"} or omit.startswith("boilerplate_"):
            return "boilerplate_related"

    evidence = _evidence_reason(meta).lower()
    gap_type = str(meta.get("gap_type") or "").lower()
    if gap_type in {"no_policy", "playbook_gap"} or evidence in {
        "no_hits",
        "zero_hits",
        "no_policy",
        "catalog_miss",
    }:
        return "missing_policy"
    if evidence in {
        "low_concept_overlap",
        "low_relevance_score",
        "low_score",
        "weak_retrieval",
    }:
        return "retrieval_weak"
    if evidence in {
        "low_routing_confidence",
        "low_routing_strict_no_candidate_hits",
        "routing_or_skip",
        "skipped_boilerplate",
        "boilerplate",
    } or source == "obligation_ipc" and "routing" in evidence:
        if evidence in {"skipped_boilerplate", "boilerplate"}:
            return "boilerplate_related"
        return "routing_skip"
    if source == "obligation_ipc" and materiality in {"hard", "soft"}:
        return "boilerplate_related"
    return "other"


def split_ipc_findings(
    findings: list[dict[str, Any]],
    *,
    section_title_by_id: dict[str, str] | None = None,
    omit_reason_by_id: dict[str, str] | None = None,
) -> dict[str, Any]:
    titles = section_title_by_id or {}
    omits = omit_reason_by_id or {}
    buckets: dict[str, list[dict[str, Any]]] = {
        "boilerplate_related": [],
        "missing_policy": [],
        "retrieval_weak": [],
        "routing_skip": [],
        "other": [],
    }
    ipc_rows: list[dict[str, Any]] = []
    for finding in findings:
        meta = finding.get("metadata") if isinstance(finding.get("metadata"), dict) else {}
        source = str(meta.get("source") or "")
        gap_type = str(meta.get("gap_type") or "")
        status = str(finding.get("status") or "")
        status_u = status.upper()
        is_ipc_status = status_u in {
            "INSUFFICIENT_POLICY_CONTEXT",
            "INCONCLUSIVE",
        }
        if not is_ipc_status:
            continue
        # Count real IPC / gap rows — not every thin inconclusive compare note.
        if (
            source not in {"obligation_ipc", "playbook_compare", "section_first_final", "obligation_compare"}
            and not gap_type
            and status_u != "INSUFFICIENT_POLICY_CONTEXT"
        ):
            continue
        if source in {"playbook_compare", "section_first_final", "obligation_compare"} and status_u == "INCONCLUSIVE":
            # Resolved-path inconclusive is not volume-IPC for content handoff.
            if not gap_type:
                continue
        sid = str(finding.get("contract_section_id") or "").strip()
        title = titles.get(sid) or str(finding.get("dimension_label") or sid)
        omit_reason = omits.get(sid) or ""
        if isinstance(omit_reason, dict):
            omit_reason = str(omit_reason.get("omit_reason") or "")
        bucket = classify_ipc_finding_split(
            finding,
            section_title=title,
            omit_reason=str(omit_reason),
        )
        row = {
            "contract_section_id": sid,
            "title": title,
            "status": finding.get("status"),
            "source": meta.get("source"),
            "evidence_reason": _evidence_reason(meta),
            "ipc_split": bucket,
            "omit_reason": omit_reason or None,
            "finding_id": finding.get("finding_id"),
        }
        buckets[bucket].append(row)
        ipc_rows.append(row)

    counts = {k: len(v) for k, v in buckets.items()}
    return {
        "ipc_total": len(ipc_rows),
        "counts": counts,
        "buckets": buckets,
        "rows": ipc_rows,
    }
