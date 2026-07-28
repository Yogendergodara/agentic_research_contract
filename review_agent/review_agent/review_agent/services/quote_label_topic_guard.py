"""Post-compare guard — fail-closed when contract quote topic ≠ finding label/claim (C1).

Unlike topic_mismatch_guard (section categories vs policy hit), this catches
quote-vs-label mismatches (e.g. governing-law cite + confidentiality claim).
Default OFF via ReviewSettings; counter-only mode proves the class before downgrade.

C1-extend: also apply to ComplianceFinding lists (final-verify / grounding entry)
so section_first_final residuals are covered.
"""

from __future__ import annotations

import re
from typing import Any

from document_core.schemas.compliance import (
    ComplianceFinding,
    ComplianceStatus,
    Severity,
)
from document_core.schemas.taxonomy import BROAD_POLICY_CATEGORIES, normalize_categories
from review_agent.schemas.section_compare import SectionCompareItem
from review_agent.services.section_category_lexical import infer_categories_from_text

_SUFFIX = (
    " (Quote-label topic mismatch — claim not supported by cited contract text.)"
)

_ABSENCE_CLAIM_RE = re.compile(
    r"(?i)\b(?:no|not|does\s+not|do\s+not|without|absent|missing|lack(?:s|ing)?)\b"
    r".{0,80}\b(?:confidential|privacy|retention|indemn)",
)

_PROCEDURAL_CATS = frozenset({"governing_law"})


def _specific_cats(categories: list[str]) -> set[str]:
    return {
        c
        for c in normalize_categories(categories)
        if c not in BROAD_POLICY_CATEGORIES
    }


def _is_absence_claim(label: str, rationale: str) -> bool:
    blob = f"{label} {rationale}".strip()
    return bool(_ABSENCE_CLAIM_RE.search(blob))


def _status_is_gap_candidate(status: ComplianceStatus | str) -> bool:
    if isinstance(status, ComplianceStatus):
        return status in (
            ComplianceStatus.NON_COMPLIANT,
            ComplianceStatus.INCONCLUSIVE,
        )
    return str(status) in (
        ComplianceStatus.NON_COMPLIANT.value,
        ComplianceStatus.INCONCLUSIVE.value,
    )


def quote_label_topic_mismatch_fields(
    *,
    status: ComplianceStatus | str,
    contract_quote: str,
    dimension_label: str,
    rationale: str,
) -> bool:
    """Core detector shared by compare-items and findings paths."""
    if not _status_is_gap_candidate(status):
        return False

    quote = (contract_quote or "").strip()
    if not quote:
        return False

    label = (dimension_label or "").strip()
    rationale_snip = (rationale or "").strip()[:200]
    label_blob = f"{label} {rationale_snip}".strip()

    quote_cats = _specific_cats(infer_categories_from_text(quote))
    label_cats = _specific_cats(infer_categories_from_text(label_blob))

    if (
        _is_absence_claim(label, rationale or "")
        and quote_cats
        and quote_cats <= _PROCEDURAL_CATS
        and (
            "confidentiality" in label_cats
            or "privacy" in label_cats
            or "data_retention" in label_cats
            or "indemnity" in label_cats
            or _ABSENCE_CLAIM_RE.search(label_blob)
        )
    ):
        return True

    if not quote_cats or not label_cats:
        return False
    return quote_cats.isdisjoint(label_cats)


def quote_label_topic_mismatch(item: SectionCompareItem) -> bool:
    """True when specific quote cats and label/claim cats are disjoint (or absence hard-keep)."""
    return quote_label_topic_mismatch_fields(
        status=item.status,
        contract_quote=item.contract_quote,
        dimension_label=item.dimension_label,
        rationale=item.rationale,
    )


def finding_quote_label_topic_mismatch(finding: ComplianceFinding) -> bool:
    return quote_label_topic_mismatch_fields(
        status=finding.status,
        contract_quote=finding.contract_quote,
        dimension_label=finding.dimension_label,
        rationale=finding.rationale,
    )


def _downgrade_item(item: SectionCompareItem) -> SectionCompareItem:
    rationale = item.rationale or ""
    if _SUFFIX not in rationale:
        rationale = f"{rationale}{_SUFFIX}"
    return item.model_copy(
        update={
            "status": ComplianceStatus.INSUFFICIENT_POLICY_CONTEXT,
            "severity": Severity.INFO,
            "contract_quote": "",
            "policy_quote": "",
            "rationale": rationale,
            "confidence": 0.9,
            "policy_quote_populated": False,
        }
    )


def _downgrade_finding(finding: ComplianceFinding) -> ComplianceFinding:
    """DA-4 exit: IPC + empty quotes so finding leaves cite-ung set."""
    rationale = finding.rationale or ""
    if _SUFFIX not in rationale:
        rationale = f"{rationale}{_SUFFIX}"
    meta = dict(finding.metadata or {})
    meta["quote_label_topic_mismatch"] = True
    meta["prior_status"] = finding.status.value
    meta["grounding_skip_reason"] = "ipc_no_quote_claim"
    meta["cite_claim"] = False
    return finding.model_copy(
        update={
            "status": ComplianceStatus.INSUFFICIENT_POLICY_CONTEXT,
            "severity": Severity.INFO,
            "contract_quote": "",
            "policy_quote": "",
            "rationale": rationale,
            "grounded": False,
            "metadata": meta,
        }
    )


def apply_quote_label_topic_guard(
    items: list[SectionCompareItem],
    *,
    counter_only: bool = False,
) -> tuple[list[SectionCompareItem], dict[str, int]]:
    """Detect (and optionally IPC-strip) quote-vs-label topic mismatches on compare items."""
    detected = 0
    downgraded = 0
    result: list[SectionCompareItem] = []
    for item in items:
        if not quote_label_topic_mismatch(item):
            result.append(item)
            continue
        detected += 1
        if counter_only:
            result.append(item)
            continue
        result.append(_downgrade_item(item))
        downgraded += 1
    return result, {
        "quote_label_topic_mismatch_detected": detected,
        "quote_label_topic_mismatch_downgraded": downgraded,
    }


def apply_quote_label_topic_guard_to_findings(
    findings: list[ComplianceFinding],
    *,
    counter_only: bool = False,
) -> tuple[list[ComplianceFinding], dict[str, int]]:
    """C1-extend: same detector on findings (final-verify / grounding entry)."""
    detected = 0
    downgraded = 0
    result: list[ComplianceFinding] = []
    for finding in findings:
        if not finding_quote_label_topic_mismatch(finding):
            result.append(finding)
            continue
        detected += 1
        if counter_only:
            result.append(finding)
            continue
        result.append(_downgrade_finding(finding))
        downgraded += 1
    return result, {
        "quote_label_topic_mismatch_detected": detected,
        "quote_label_topic_mismatch_downgraded": downgraded,
        "quote_label_topic_mismatch_findings_detected": detected,
        "quote_label_topic_mismatch_findings_downgraded": downgraded,
    }


def apply_quote_label_topic_guard_stats(
    items: list[SectionCompareItem],
    *,
    enabled: bool,
    counter_only: bool,
) -> tuple[list[SectionCompareItem], dict[str, Any]]:
    """No-op when disabled; otherwise apply guard on compare items."""
    empty = {
        "quote_label_topic_mismatch_detected": 0,
        "quote_label_topic_mismatch_downgraded": 0,
    }
    if not enabled:
        return items, empty
    return apply_quote_label_topic_guard(items, counter_only=counter_only)


def apply_quote_label_topic_guard_to_findings_stats(
    findings: list[ComplianceFinding],
    *,
    enabled: bool,
    counter_only: bool,
) -> tuple[list[ComplianceFinding], dict[str, Any]]:
    """No-op when disabled; otherwise apply C1-extend on findings."""
    empty = {
        "quote_label_topic_mismatch_detected": 0,
        "quote_label_topic_mismatch_downgraded": 0,
        "quote_label_topic_mismatch_findings_detected": 0,
        "quote_label_topic_mismatch_findings_downgraded": 0,
    }
    if not enabled:
        return findings, empty
    return apply_quote_label_topic_guard_to_findings(
        findings, counter_only=counter_only
    )
