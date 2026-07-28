"""Merge obligation compare items into ComplianceFinding list (Phase R6)."""

from __future__ import annotations

import uuid
from typing import Any
from uuid import UUID

from document_core.schemas.compliance import ComplianceFinding, ComplianceStatus
from review_agent.config import ReviewSettings, get_settings
from review_agent.schemas.obligation_compare import ObligationCompareItem
from review_agent.schemas.section_compare import SectionCompareItem
from review_agent.services.catalog_gap_recommendations import policy_recommendations_for_categories
from review_agent.services.finding_dedupe import dedupe_compare_items, normalize_dimension_label
from review_agent.services.ipc_classification import apply_ipc_reason_metadata
from review_agent.services.playbook_context import PlaybookHints


def _merge_lookup_key(
    *,
    section_id: str,
    dimension_label: str,
    policy_document_id: str,
    status_value: str,
) -> tuple[str, str, str, str]:
    return (
        section_id,
        normalize_dimension_label(dimension_label),
        policy_document_id or "",
        status_value,
    )


def obligation_items_to_findings(
    items: list[ObligationCompareItem],
    *,
    routing_audit_by_obligation: dict[str, dict[str, Any]] | None = None,
    hints_by_document: dict[str, PlaybookHints] | None = None,
    settings: ReviewSettings | None = None,
    section_categories_by_id: dict[str, list[str]] | None = None,
    section_titles_by_id: dict[str, str] | None = None,
    policy_titles_by_doc: dict[str, str] | None = None,
    policy_family_by_doc: dict[str, str] | None = None,
) -> list[ComplianceFinding]:
    cfg = settings or get_settings()
    audits = routing_audit_by_obligation or {}
    categories_by_id = section_categories_by_id or {}
    titles_by_id = section_titles_by_id or {}
    titles_by_doc = policy_titles_by_doc or {}
    family_by_doc = policy_family_by_doc or {}

    shims = [
        SectionCompareItem(
            section_id=item.section_id,
            policy_document_id=item.policy_document_id,
            policy_section_id=item.policy_section_id,
            dimension_label=item.dimension_label or item.obligation_id,
            status=item.status,
            severity=item.severity,
            contract_quote=item.contract_quote,
            policy_quote=item.policy_quote,
            rationale=item.rationale,
            confidence=item.confidence,
            policy_quote_populated=item.policy_quote_populated,
            policy_populate_skip_reason=item.policy_populate_skip_reason,
        )
        for item in items
    ]
    deduped, _ = dedupe_compare_items(shims, across_policies=cfg.finding_dedupe_across_policies)

    shim_by_key = {
        _merge_lookup_key(
            section_id=s.section_id,
            dimension_label=s.dimension_label or s.section_id,
            policy_document_id=s.policy_document_id,
            status_value=s.status.value,
        ): s
        for s in deduped
    }
    item_by_key = {
        _merge_lookup_key(
            section_id=i.section_id,
            dimension_label=i.dimension_label or i.obligation_id,
            policy_document_id=i.policy_document_id,
            status_value=i.status.value,
        ): i
        for i in items
    }

    findings: list[ComplianceFinding] = []
    for key, shim in shim_by_key.items():
        item = item_by_key.get(key)
        if item is None:
            continue
        policy_doc: UUID | None = None
        if item.policy_document_id:
            try:
                policy_doc = UUID(str(item.policy_document_id))
            except ValueError:
                policy_doc = None

        hints = hints_by_document.get(str(policy_doc)) if policy_doc and hints_by_document else None
        source = (
            "obligation_ipc"
            if item.status == ComplianceStatus.INSUFFICIENT_POLICY_CONTEXT
            else "obligation_compare"
        )
        metadata: dict[str, Any] = {
            "compliance_mode": "obligation_routing",
            "obligation_id": item.obligation_id,
            "source": source,
            "confidence": item.confidence,
            "routing_audit": audits.get(item.obligation_id, {}),
        }
        if policy_doc:
            doc_key = str(policy_doc)
            title = str(titles_by_doc.get(doc_key) or "").strip()
            if title:
                metadata["policy_title"] = title
            fam = str(family_by_doc.get(doc_key) or "").strip()
            if fam:
                metadata["product_family"] = fam
        if hints and hints.policy_ref:
            metadata["policy_ref"] = hints.policy_ref
        if item.status in (
            ComplianceStatus.COMPLIANT,
            ComplianceStatus.NON_COMPLIANT,
        ) and (item.contract_quote or item.policy_quote or shim.policy_quote):
            # G2c: populated policy quotes must still MCP-verify in grounding;
            # do not mark compare-validated when only a populated policy quote exists.
            populated = bool(item.policy_quote_populated or shim.policy_quote_populated)
            if populated:
                metadata["policy_quote_populated"] = True
                if (item.contract_quote or shim.contract_quote or "").strip():
                    metadata["quote_validated_at_compare"] = True
            else:
                metadata["quote_validated_at_compare"] = True
        skip_reason = item.policy_populate_skip_reason or shim.policy_populate_skip_reason
        if skip_reason:
            metadata["policy_populate_skip_reason"] = skip_reason
        if item.status == ComplianceStatus.INSUFFICIENT_POLICY_CONTEXT:
            metadata = apply_ipc_reason_metadata(
                {**metadata, "rationale": item.rationale or ""}
            )
            section_title = str(titles_by_id.get(item.section_id) or "").strip()
            if not section_title:
                section_title = str(
                    (audits.get(item.obligation_id) or {}).get("section_title") or ""
                ).strip()
            categories = list(categories_by_id.get(item.section_id) or [])
            title_for_hints = section_title or (item.dimension_label or "")
            recommendations = policy_recommendations_for_categories(
                categories,
                section_title=title_for_hints,
            )
            if section_title:
                metadata["section_title"] = section_title
            if categories:
                metadata["section_categories"] = categories
            if recommendations:
                metadata["policy_recommendations"] = recommendations

        findings.append(
            ComplianceFinding(
                finding_id=str(uuid.uuid4()),
                dimension_id=f"{item.section_id}:{item.obligation_id}:{item.policy_section_id or 'general'}",
                dimension_label=item.dimension_label or item.obligation_id,
                status=item.status,
                severity=item.severity,
                contract_quote=shim.contract_quote or item.contract_quote,
                policy_quote=shim.policy_quote or item.policy_quote,
                contract_section_id=item.section_id,
                policy_section_id=item.policy_section_id or None,
                policy_document_id=policy_doc,
                rationale=item.rationale,
                metadata=metadata,
            )
        )
    return findings
