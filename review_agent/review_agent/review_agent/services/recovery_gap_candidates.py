"""Promote hit-backed IPC sections into F5 compare_omitted recovery (RC-07)."""

from __future__ import annotations

from document_core.schemas.compliance import ComplianceFinding, ComplianceStatus
from review_agent.schemas.section_compare import SectionCompareItem
from review_agent.schemas.section_retrieval import SectionRetrievalBundle

_RESOLVED_COMPARE_SOURCES = frozenset(
    {"playbook_compare", "section_first_final", "obligation_compare"}
)
_RESOLVED_COMPARE_STATUSES = frozenset(
    {ComplianceStatus.NON_COMPLIANT, ComplianceStatus.COMPLIANT}
)
_IPC_STATUSES = frozenset(
    {
        ComplianceStatus.INSUFFICIENT_POLICY_CONTEXT,
        ComplianceStatus.INCONCLUSIVE,
    }
)


def _section_has_resolved_compare(
    section_id: str,
    *,
    compare_items: list[SectionCompareItem],
    findings: list[ComplianceFinding],
) -> bool:
    for item in compare_items:
        if item.section_id != section_id:
            continue
        if item.status in (ComplianceStatus.NON_COMPLIANT, ComplianceStatus.COMPLIANT):
            return True
    for finding in findings:
        if finding.contract_section_id != section_id:
            continue
        if finding.status not in (ComplianceStatus.NON_COMPLIANT, ComplianceStatus.COMPLIANT):
            continue
        source = str((finding.metadata or {}).get("source") or "")
        if source in _RESOLVED_COMPARE_SOURCES:
            return True
        if str((finding.metadata or {}).get("compliance_mode") or "") in _RESOLVED_COMPARE_SOURCES:
            return True
    return False


def list_sections_with_compare_findings(
    *,
    compare_items: list[SectionCompareItem],
    findings: list[ComplianceFinding],
) -> list[str]:
    """Section IDs that entered section compare (incl. IPC items), plus resolve-source findings.

    Membership matches historical ``count_sections_with_compare_findings`` semantics:
    raw ``compare_items`` union final findings with source/mode in
    ``playbook_compare`` / ``section_first_final`` / ``obligation_compare``.
    This is entered-compare coverage, not post-arbitration survival.
    """
    section_ids: set[str] = set()
    for item in compare_items:
        sid = str(getattr(item, "section_id", "") or "").strip()
        if sid:
            section_ids.add(sid)
    for finding in findings:
        sid = str(finding.contract_section_id or "").strip()
        if not sid:
            continue
        meta = finding.metadata or {}
        source = str(meta.get("source") or "")
        compliance_mode = str(meta.get("compliance_mode") or "")
        if source in _RESOLVED_COMPARE_SOURCES or compliance_mode in _RESOLVED_COMPARE_SOURCES:
            section_ids.add(sid)
    return sorted(section_ids)


def count_sections_with_compare_findings(
    *,
    compare_items: list[SectionCompareItem],
    findings: list[ComplianceFinding],
) -> int:
    """Unique sections that received a real compare finding, regardless of verdict."""
    return len(
        list_sections_with_compare_findings(
            compare_items=compare_items,
            findings=findings,
        )
    )


def promote_recovery_compare_omitted_gaps(
    *,
    compare_items: list[SectionCompareItem],
    bundles: dict[str, SectionRetrievalBundle],
    obligation_findings: list[ComplianceFinding],
    section_findings: list[ComplianceFinding],
    compare_omitted_gap_ids: list[str],
    gap_section_ids: list[str],
    enabled: bool = True,
) -> tuple[list[str], list[str], list[str]]:
    """Return updated gap lists and promoted section ids (idempotent)."""
    if not enabled:
        return list(compare_omitted_gap_ids), list(gap_section_ids), []

    all_findings = list(section_findings) + list(obligation_findings)
    omitted_set = set(compare_omitted_gap_ids)
    promoted: list[str] = []

    for section_id, bundle in bundles.items():
        if not bundle.policy_hits or section_id in omitted_set:
            continue
        if _section_has_resolved_compare(
            section_id,
            compare_items=compare_items,
            findings=all_findings,
        ):
            continue
        section_scoped = [f for f in all_findings if f.contract_section_id == section_id]
        compared = any(item.section_id == section_id for item in compare_items)
        if not section_scoped and not compared:
            continue
        section_compare_items = [
            item for item in compare_items if item.section_id == section_id
        ]
        ipc_compare_only = bool(section_compare_items) and all(
            item.status in _IPC_STATUSES for item in section_compare_items
        )
        if section_scoped and not all(f.status in _IPC_STATUSES for f in section_scoped):
            if not ipc_compare_only:
                continue
        promoted.append(section_id)
        omitted_set.add(section_id)

    compare_omitted = list(dict.fromkeys([*compare_omitted_gap_ids, *promoted]))
    gap_ids = list(dict.fromkeys([*gap_section_ids, *promoted]))
    return compare_omitted, gap_ids, promoted
