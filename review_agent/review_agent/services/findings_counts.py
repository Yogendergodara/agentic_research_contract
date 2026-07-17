"""Single source for findings severity/status counts (Phase 3)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from document_core.schemas.compliance import ComplianceFinding, ComplianceStatus


def compute_findings_counts(findings: Sequence[ComplianceFinding]) -> dict[str, int]:
    """Count findings by severity and status — used by generator and platform artifacts."""
    counts: dict[str, int] = {
        "total": len(findings),
        "non_compliant": 0,
        "critical": 0,
        "important": 0,
        "info": 0,
        "policy_conflict": 0,
        "compliant": 0,
        "inconclusive": 0,
        "insufficient_policy_context": 0,
    }
    for finding in findings:
        severity = (
            finding.severity.value
            if hasattr(finding.severity, "value")
            else str(finding.severity)
        )
        if severity == "critical":
            counts["critical"] += 1
        elif severity == "important":
            counts["important"] += 1
        elif severity == "info":
            counts["info"] += 1

        status = finding.status
        if status == ComplianceStatus.NON_COMPLIANT:
            counts["non_compliant"] += 1
        elif status == ComplianceStatus.POLICY_CONFLICT:
            counts["policy_conflict"] += 1
        elif status == ComplianceStatus.COMPLIANT:
            counts["compliant"] += 1
        elif status == ComplianceStatus.INCONCLUSIVE:
            counts["inconclusive"] += 1
        elif status == ComplianceStatus.INSUFFICIENT_POLICY_CONTEXT:
            counts["insufficient_policy_context"] += 1
    return counts


def counts_from_finding_dicts(findings: Sequence[dict[str, Any]]) -> dict[str, int]:
    """Build counts from serialized finding dicts (e.g. artifacts.report.findings)."""
    parsed: list[ComplianceFinding] = []
    for raw in findings:
        if isinstance(raw, dict):
            parsed.append(ComplianceFinding.model_validate(raw))
    return compute_findings_counts(parsed)
