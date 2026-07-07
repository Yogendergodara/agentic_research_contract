"""Verdict trust gates — production COMPLIANT/NC requires grounded policy evidence (Phase VT)."""

from __future__ import annotations

from typing import Any

from document_core.schemas.compliance import ComplianceFinding, ComplianceStatus
from review_agent.config import ReviewSettings, get_settings

_VERDICT_STATUSES = frozenset(
    {ComplianceStatus.COMPLIANT, ComplianceStatus.NON_COMPLIANT}
)
_CATALOG_GAP_MARKERS = (
    "no policy text",
    "does not explicitly",
    "does not address",
    "does not specify",
    "does not require",
    "does not cover",
    "not covered by",
    "lacks specific",
    "no policy text provided",
)


def _routing_confidence(meta: dict[str, Any]) -> float | None:
    audit = meta.get("routing_audit")
    if not isinstance(audit, dict):
        return None
    raw = audit.get("routing_confidence")
    if raw is None:
        raw = audit.get("confidence")
    try:
        return float(raw)
    except (TypeError, ValueError):
        return None


def calibrate_finding_confidence(
    finding: ComplianceFinding,
    *,
    settings: ReviewSettings | None = None,
) -> ComplianceFinding:
    """Cap reported confidence by routing confidence and grounding quality."""
    cfg = settings or get_settings()
    meta = dict(finding.metadata or {})
    raw_conf = meta.get("confidence")
    try:
        confidence = float(raw_conf) if raw_conf is not None else 1.0
    except (TypeError, ValueError):
        confidence = 1.0

    if cfg.verdict_cap_confidence_by_routing:
        route_conf = _routing_confidence(meta)
        if route_conf is not None:
            confidence = min(confidence, max(0.0, route_conf))
        if finding.grounded is False or meta.get("grounding_failed"):
            confidence = min(confidence, 0.45)
        if not (finding.policy_quote or "").strip():
            confidence = min(confidence, 0.4)

    if finding.status in (
        ComplianceStatus.INSUFFICIENT_POLICY_CONTEXT,
        ComplianceStatus.INCONCLUSIVE,
    ):
        audit = meta.get("routing_audit")
        evidence_reason = ""
        if isinstance(audit, dict):
            evidence = audit.get("evidence")
            if isinstance(evidence, dict):
                evidence_reason = str(evidence.get("reason") or "")
        if evidence_reason in ("low_routing_confidence", "routing_or_skip"):
            confidence = min(confidence, 0.35)
        elif evidence_reason in (
            "low_relevance_score",
            "insufficient_evidence",
            "low_concept_overlap",
            "insufficient_hits",
        ):
            confidence = min(confidence, 0.45)
        ipc_class = meta.get("ipc_reason_class")
        if ipc_class in ("routing_skip", "retrieval_weak"):
            confidence = min(confidence, 0.4)

    meta["confidence"] = round(confidence, 3)
    meta["confidence_calibrated"] = True
    return finding.model_copy(update={"metadata": meta})


def _needs_policy_quote(
    finding: ComplianceFinding,
    *,
    settings: ReviewSettings,
) -> bool:
    if finding.status == ComplianceStatus.COMPLIANT:
        return settings.verdict_require_policy_quote_for_compliant
    if finding.status == ComplianceStatus.NON_COMPLIANT:
        return settings.verdict_require_policy_quote_for_non_compliant
    return False


def _policy_quote_sufficient(quote: str | None, *, min_chars: int) -> bool:
    return len((quote or "").strip()) >= min_chars


def apply_verdict_trust_gates(
    findings: list[ComplianceFinding],
    *,
    settings: ReviewSettings | None = None,
) -> tuple[list[ComplianceFinding], list[str], dict[str, int]]:
    """Downgrade ungrounded verdicts; calibrate confidence. Returns (findings, warnings, stats)."""
    cfg = settings or get_settings()
    if not cfg.verdict_trust_gates_enabled:
        return list(findings), [], {}

    out: list[ComplianceFinding] = []
    warnings: list[str] = []
    stats = {
        "verdict_downgrade_empty_policy_quote": 0,
        "verdict_downgrade_ungrounded": 0,
        "verdict_confidence_calibrated": 0,
        "verdict_catalog_gap_tagged": 0,
    }

    for finding in findings:
        updated = finding
        meta = dict(finding.metadata or {})

        if (
            finding.status in _VERDICT_STATUSES
            and _needs_policy_quote(finding, settings=cfg)
            and not _policy_quote_sufficient(
                finding.policy_quote,
                min_chars=cfg.verdict_min_policy_quote_chars,
            )
        ):
            prior = finding.status.value
            meta["prior_status"] = prior
            meta["verdict_downgrade_reason"] = "missing_policy_quote"
            updated = finding.model_copy(
                update={
                    "status": ComplianceStatus.INCONCLUSIVE,
                    "metadata": meta,
                    "grounded": False,
                }
            )
            stats["verdict_downgrade_empty_policy_quote"] += 1
            warnings.append(
                f"verdict trust: {finding.dimension_label} downgraded ({prior} without policy quote)"
            )

        elif (
            finding.status in _VERDICT_STATUSES
            and (updated.grounded is False or meta.get("grounding_failed"))
            and cfg.verdict_downgrade_ungrounded_verdicts
        ):
            prior = updated.status.value
            meta = dict(updated.metadata or {})
            meta["prior_status"] = prior
            meta["verdict_downgrade_reason"] = "grounding_failed"
            updated = updated.model_copy(
                update={
                    "status": ComplianceStatus.INCONCLUSIVE,
                    "metadata": meta,
                }
            )
            stats["verdict_downgrade_ungrounded"] += 1
            warnings.append(
                f"verdict trust: {updated.dimension_label} downgraded (ungrounded {prior})"
            )

        if (
            updated.status == ComplianceStatus.INSUFFICIENT_POLICY_CONTEXT
            and meta.get("review_outcome") != "catalog_gap"
        ):
            rationale_lower = (updated.rationale or "").lower()
            if any(marker in rationale_lower for marker in _CATALOG_GAP_MARKERS):
                meta = dict(updated.metadata or {})
                meta["review_outcome"] = "catalog_gap"
                updated = updated.model_copy(update={"metadata": meta})
                stats["verdict_catalog_gap_tagged"] += 1

        calibrated = calibrate_finding_confidence(updated, settings=cfg)
        if (calibrated.metadata or {}).get("confidence_calibrated"):
            stats["verdict_confidence_calibrated"] += 1
        out.append(calibrated)

    return out, warnings, stats
