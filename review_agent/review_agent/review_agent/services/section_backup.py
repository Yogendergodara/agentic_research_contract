"""Fix B — trusted-decisive check for section-compare cutover backup.

When section_backup_require_trusted_decisive is ON, sections whose only
COMPLIANT/NON_COMPLIANT obligation findings are product-family-incompatible
stay eligible for section LLM (backup). No extra LLM calls.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from document_core.schemas.compliance import ComplianceFinding, ComplianceStatus
from document_core.services.product_family import (
    allowed_families_for_text,
    is_product_family_incompatible,
    resolve_product_family,
)


_DECISIVE = frozenset(
    {ComplianceStatus.COMPLIANT, ComplianceStatus.NON_COMPLIANT}
)


def _meta(finding: ComplianceFinding) -> dict[str, Any]:
    raw = finding.metadata
    return raw if isinstance(raw, dict) else {}


def _doc_id(finding: ComplianceFinding) -> str:
    raw = finding.policy_document_id
    if raw is None:
        return ""
    if isinstance(raw, UUID):
        return str(raw)
    return str(raw).strip()


def finding_is_trusted_decisive(
    finding: ComplianceFinding,
    *,
    section_title: str = "",
    section_body: str = "",
    policy_titles_by_doc: dict[str, str] | None = None,
    policy_family_by_doc: dict[str, str] | None = None,
) -> bool:
    """True when finding is C/NC and policy family is allowed for this section."""
    if finding.status not in _DECISIVE:
        return False

    meta = dict(_meta(finding))
    doc_id = _doc_id(finding)
    title = str(meta.get("policy_title") or "").strip()
    titles = policy_titles_by_doc or {}
    families = policy_family_by_doc or {}
    if not title and doc_id:
        title = str(titles.get(doc_id) or "").strip()
    if not meta.get("product_family") and doc_id and families.get(doc_id):
        meta["product_family"] = families[doc_id]

    # Cannot trust same-family without any policy identity.
    if not doc_id and not title and not str(meta.get("product_family") or "").strip():
        return False

    family = resolve_product_family(document_title=title, metadata=meta)
    allow = allowed_families_for_text(title=section_title or "", body=section_body or "")
    return not is_product_family_incompatible(family, allow)


def section_ids_needing_backup_for_untrusted_decisive(
    findings: list[ComplianceFinding],
    *,
    section_titles_by_id: dict[str, str] | None = None,
    policy_titles_by_doc: dict[str, str] | None = None,
    policy_family_by_doc: dict[str, str] | None = None,
) -> set[str]:
    """Sections with obligation findings but no trusted C/NC (Fix B expansion)."""
    titles = section_titles_by_id or {}
    by_section: dict[str, list[ComplianceFinding]] = {}
    for finding in findings:
        sid = str(finding.contract_section_id or "").strip()
        if not sid:
            continue
        by_section.setdefault(sid, []).append(finding)

    out: set[str] = set()
    for sid, items in by_section.items():
        if any(
            finding_is_trusted_decisive(
                f,
                section_title=titles.get(sid, ""),
                section_body="",
                policy_titles_by_doc=policy_titles_by_doc,
                policy_family_by_doc=policy_family_by_doc,
            )
            for f in items
        ):
            continue
        # No trusted decisive: need backup if anything was "decisive-looking"
        # (C/NC/CONFLICT) or we already rely on classic IPC/INC path separately.
        if any(
            f.status
            in (
                ComplianceStatus.COMPLIANT,
                ComplianceStatus.NON_COMPLIANT,
                ComplianceStatus.POLICY_CONFLICT,
            )
            for f in items
        ):
            out.add(sid)
    return out


def policy_identity_maps_from_indexed(
    indexed_policies: list[Any] | None,
) -> tuple[dict[str, str], dict[str, str]]:
    """Build policy_document_id → title / product_family from indexed policies."""
    titles: dict[str, str] = {}
    families: dict[str, str] = {}
    for pol in indexed_policies or []:
        if isinstance(pol, dict):
            doc_id = str(pol.get("document_id") or "").strip()
            title = str(pol.get("title") or "").strip()
            meta = pol.get("metadata") if isinstance(pol.get("metadata"), dict) else {}
        else:
            doc_id = str(getattr(pol, "document_id", "") or "").strip()
            title = str(getattr(pol, "title", "") or "").strip()
            meta = getattr(pol, "metadata", None)
            meta = meta if isinstance(meta, dict) else {}
        if not doc_id:
            continue
        if title:
            titles[doc_id] = title
        fam = meta.get("product_family")
        if fam:
            families[doc_id] = str(fam)
    return titles, families
