"""Render-time finding partition / labels for counsel reports (Phase B).

Does not mutate report.findings — callers pass a list and get new lists.
"""

from __future__ import annotations

from document_core.schemas.compliance import ComplianceFinding, ComplianceStatus, Severity
from review_agent.services.ipc_classification import classify_ipc_reason_class

_IPC_REASON_LABELS: dict[str, str] = {
    "catalog_gap": "Catalog / policy library gap",
    "routing_skip": "Routing skipped compare",
    "retrieval_weak": "Weak policy retrieval",
    "boilerplate": "Boilerplate / low substance",
    "compare_failed": "Compare failed",
    "unknown": "Insufficient policy context",
}

_SEVERITY_RANK: dict[str, int] = {
    Severity.CRITICAL.value: 3,
    Severity.IMPORTANT.value: 2,
    Severity.INFO.value: 1,
    "critical": 3,
    "important": 2,
    "info": 1,
}


def is_thin_inconclusive(finding: ComplianceFinding) -> bool:
    """INCONCLUSIVE with empty policy_quote — flag only, never invent quotes."""
    if finding.status != ComplianceStatus.INCONCLUSIVE:
        return False
    return not (finding.policy_quote or "").strip()


def thin_evidence_source_hint(finding: ComplianceFinding) -> str:
    """Optional display hint: downgrade_source → gap_type → source."""
    meta = finding.metadata or {}
    for key in ("downgrade_source", "gap_type", "source"):
        value = str(meta.get(key) or "").strip()
        if value:
            return value[:80]
    return ""


def ipc_reason_class_for_finding(finding: ComplianceFinding) -> str:
    meta = finding.metadata or {}
    existing = str(meta.get("ipc_reason_class") or "").strip()
    if existing:
        return existing
    audit = meta.get("routing_audit")
    return classify_ipc_reason_class(
        gap_type=str(meta.get("gap_type") or ""),
        source=str(meta.get("source") or ""),
        rationale=str(finding.rationale or meta.get("rationale") or ""),
        routing_audit=audit if isinstance(audit, dict) else None,
        review_outcome=str(meta.get("review_outcome") or ""),
    )


def ipc_reason_label(finding: ComplianceFinding) -> str:
    """Counsel-facing label from ipc_reason_class (class keys only).

    Evidence codes retrieval_error / expand_error / expand_budget_exhausted
    classify as retrieval_weak → 'Weak policy retrieval' (no extra label rows).
    """
    cls = ipc_reason_class_for_finding(finding)
    return _IPC_REASON_LABELS.get(cls, _IPC_REASON_LABELS["unknown"])


def _severity_rank(finding: ComplianceFinding) -> int:
    raw = finding.severity.value if hasattr(finding.severity, "value") else str(finding.severity)
    return _SEVERITY_RANK.get(raw, 0)


def sort_findings_stable(items: list[ComplianceFinding]) -> list[ComplianceFinding]:
    """Sort by (section_id asc, severity desc, finding_id asc). Empty section_id last."""

    def key(f: ComplianceFinding) -> tuple:
        sid = str(f.contract_section_id or "").strip()
        empty = 1 if not sid else 0
        return (empty, sid, -_severity_rank(f), str(f.finding_id or ""))

    return sorted(items, key=key)


def partition_findings_for_report(
    findings: list[ComplianceFinding],
) -> tuple[list[ComplianceFinding], list[ComplianceFinding]]:
    """Split compare vs IPC for markdown. Does not mutate input list/objects."""
    compare: list[ComplianceFinding] = []
    ipc: list[ComplianceFinding] = []
    for finding in findings:
        if finding.status == ComplianceStatus.INSUFFICIENT_POLICY_CONTEXT:
            ipc.append(finding)
        else:
            compare.append(finding)
    return compare, sort_findings_stable(ipc)


def finding_display_title(finding: ComplianceFinding) -> str:
    """section_title from metadata, else dimension_label (B1 — IPC cards)."""
    meta = finding.metadata or {}
    title = str(meta.get("section_title") or "").strip()
    if title:
        return title
    return str(finding.dimension_label or "").strip() or "Finding"
