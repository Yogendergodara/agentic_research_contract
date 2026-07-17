"""Thin universal validation for obligation compare items (Phase R7)."""

from __future__ import annotations

import re

from document_core.schemas.compliance import ComplianceStatus, Severity
from document_core.schemas.taxonomy import normalize_categories
from review_agent.schemas.obligation import ContractObligation
from review_agent.schemas.obligation_compare import ObligationCompareItem
from review_agent.services.retrieval_relevance import is_incompatible_policy_categories


def _ipc_item(
    item: ObligationCompareItem,
    *,
    reason: str,
) -> ObligationCompareItem:
    return item.model_copy(
        update={
            "status": ComplianceStatus.INSUFFICIENT_POLICY_CONTEXT,
            "severity": Severity.INFO,
            "policy_quote": "",
            "rationale": f"Routing validation blocked compare: {reason}"[:2000],
            "confidence": 0.85,
        }
    )


def _term_absent_from_obligation(
    item: ObligationCompareItem,
    obligation: ContractObligation,
) -> bool:
    """NC on a policy term that does not appear in the obligation span → false gap."""
    dim = (item.dimension_label or "").strip()
    if item.status != ComplianceStatus.NON_COMPLIANT or not dim:
        return False
    match = re.search(r"definition of\s+(.+)$", dim, re.IGNORECASE)
    term = (match.group(1) if match else dim).strip().strip('"').lower()
    if len(term) < 4:
        return False
    # Bag-of-words: all significant words must be absent to suppress NC.
    # Strictly less aggressive than exact substring: a paraphrase that uses
    # even one key word from the term will NOT be suppressed.
    term_words = [w for w in term.split() if len(w) > 3]
    if not term_words:
        return False
    text_lower = (obligation.text or "").lower()
    return not any(word in text_lower for word in term_words)


def validate_obligation_compare_items(
    items: list[ObligationCompareItem],
    *,
    obligations_by_id: dict[str, ContractObligation],
    allowed_doc_ids: set[str],
    candidate_doc_ids_by_obligation: dict[str, set[str]],
    section_categories_by_id: dict[str, list[str]] | None = None,
    section_titles_by_id: dict[str, str] | None = None,
    policy_categories_by_doc: dict[str, list[str]] | None = None,
) -> tuple[list[ObligationCompareItem], list[str], int]:
    validated: list[ObligationCompareItem] = []
    warnings: list[str] = []
    rejected = 0

    for item in items:
        obligation = obligations_by_id.get(item.obligation_id)
        if obligation and obligation.is_boilerplate:
            if item.status == ComplianceStatus.NON_COMPLIANT:
                validated.append(_ipc_item(item, reason="boilerplate_obligation"))
                rejected += 1
                continue

        if obligation and _term_absent_from_obligation(item, obligation):
            validated.append(_ipc_item(item, reason="unused_policy_term"))
            rejected += 1
            continue

        candidates = candidate_doc_ids_by_obligation.get(item.obligation_id, set())
        policy_id = str(item.policy_document_id or "").strip()
        if (
            policy_id
            and candidates
            and policy_id not in candidates
            and policy_id not in allowed_doc_ids
            and item.status in (ComplianceStatus.COMPLIANT, ComplianceStatus.NON_COMPLIANT)
        ):
            validated.append(_ipc_item(item, reason="no_invented_policies"))
            rejected += 1
            warnings.append(
                f"obligation {item.obligation_id}: policy {policy_id} outside candidate fence"
            )
            continue

        if (
            policy_id
            and allowed_doc_ids
            and policy_id not in allowed_doc_ids
            and item.status in (ComplianceStatus.COMPLIANT, ComplianceStatus.NON_COMPLIANT)
        ):
            validated.append(_ipc_item(item, reason="tenant_doc_missing"))
            rejected += 1
            continue

        policy_cats = (policy_categories_by_doc or {}).get(policy_id, [])
        section_cats = list((section_categories_by_id or {}).get(item.section_id, []))
        obligation_type = (obligation.obligation_type if obligation else "") or ""
        if obligation_type:
            section_cats = normalize_categories(section_cats + [obligation_type])
        section_title = (section_titles_by_id or {}).get(item.section_id, "")
        if (
            policy_id
            and policy_cats
            and item.status in (ComplianceStatus.COMPLIANT, ComplianceStatus.NON_COMPLIANT)
            and is_incompatible_policy_categories(section_cats, section_title, policy_cats)
        ):
            validated.append(_ipc_item(item, reason="incompatible_policy_family"))
            rejected += 1
            warnings.append(
                f"obligation {item.obligation_id}: incompatible policy family for section {item.section_id}"
            )
            continue

        validated.append(item)

    return validated, warnings, rejected
