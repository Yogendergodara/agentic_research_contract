"""H2 — Policy-quote ↔ obligation topic guard (false-C / off-topic C|NC).

Fails closed when a decisive obligation_compare finding cites a marketing or
off-topic policy_quote. Downgrades to INCONCLUSIVE and keeps quotes.

Default OFF via ReviewSettings.obligation_policy_quote_topic_guard_enabled.
Does NOT prefer Privacy hits, mutate retrieval, or strip quotes (unlike C1).

Topic packs aligned with temp_java_sync/phase_mso_h0_quote_audit.py — keep in sync.
"""

from __future__ import annotations

from typing import Any

from document_core.schemas.compliance import (
    ComplianceFinding,
    ComplianceStatus,
    Severity,
)

_SUFFIX = (
    " (Policy-quote topic mismatch — decisive verdict not supported by "
    "cited policy text.)"
)

# Keep in sync with phase_mso_h0_quote_audit._MARKETING_MARKERS
_MARKETING_MARKERS = (
    "best work of your lives",
    "help you and your team",
    "here at atlassian, our goal",
    "running smoothly, quickly",
    "products and services running smoothly",
)

# Keep in sync with phase_mso_h0_quote_audit._TOPIC_PACKS
_TOPIC_PACKS: dict[str, dict[str, tuple[str, ...]]] = {
    "indemnification": {
        "need": (
            "indemnif",
            "defend",
            "third-party claim",
            "third party claim",
            "infringement",
        ),
        "bad": (
            "best work of your lives",
            "help you and your team",
            "copyright",
            "dmca",
        ),
    },
    "notices": {
        "need": ("notice", "notify", "notification", "written notice", "email"),
        "bad": (),
    },
    "consent": {
        "need": (
            "consent",
            "consents",
            "disclosure",
            "personal data",
            "customer data",
        ),
        "bad": ("best work of your lives",),
    },
    "assignment": {
        "need": ("assign", "assignment", "transfer"),
        "bad": ("best work of your lives",),
    },
    "data_subject": {
        "need": (
            "data subject",
            "assistance",
            "personal data",
            "dsr",
            "access request",
        ),
        "bad": ("best work of your lives",),
    },
    "access_restriction": {
        "need": ("must not", "shall not", "access", "install", "permit anyone"),
        "bad": ("best work of your lives", "indemnif"),
    },
    "general": {
        "need": (),
        "bad": ("best work of your lives", "help you and your team"),
    },
}

_NEED_MISS_FAMILIES = frozenset(
    {
        "indemnification",
        "consent",
        "assignment",
        "data_subject",
        "access_restriction",
    }
)

_DECISIVE = frozenset(
    {
        ComplianceStatus.COMPLIANT,
        ComplianceStatus.NON_COMPLIANT,
    }
)


def _norm(text: str) -> str:
    return " ".join((text or "").lower().split())


def _keyword_hit(text: str, needles: tuple[str, ...]) -> list[str]:
    n = _norm(text)
    return [k for k in needles if k and k in n]


def _quote_has_marketing(pq: str) -> bool:
    n = _norm(pq)
    return any(m in n for m in _MARKETING_MARKERS)


def infer_topic_family(finding: ComplianceFinding) -> str:
    """Mirror H0 _topic_family for runtime findings."""
    meta = finding.metadata or {}
    dim = _norm(str(finding.dimension_label or meta.get("dimension_label") or ""))
    otype = _norm(str(meta.get("obligation_type") or ""))
    text = _norm(
        str(finding.rationale or "") + " " + str(finding.contract_quote or "")
    )
    blob = f"{dim} {otype} {text}"
    if "indemnif" in blob:
        return "indemnification"
    if "data subject" in blob or "dsr" in blob or "assistance with data" in dim:
        return "data_subject"
    if "consent" in blob:
        return "consent"
    if "assign" in blob:
        return "assignment"
    if "notice" in blob:
        return "notices"
    if "must not" in text or "shall not" in text or "install" in text:
        return "access_restriction"
    return "general"


def _status_decisive(status: ComplianceStatus | str) -> bool:
    if isinstance(status, ComplianceStatus):
        return status in _DECISIVE
    return str(status) in {
        ComplianceStatus.COMPLIANT.value,
        ComplianceStatus.NON_COMPLIANT.value,
    }


def _is_obligation_compare(finding: ComplianceFinding) -> bool:
    meta = finding.metadata or {}
    return str(meta.get("source") or "") == "obligation_compare"


def policy_quote_topic_mismatch(
    finding: ComplianceFinding,
) -> tuple[bool, list[str], str]:
    """Return (mismatch, reasons, topic_family).

    Only evaluates obligation_compare + C/NC. Otherwise (False, [], family).
    """
    family = infer_topic_family(finding)
    if not _is_obligation_compare(finding):
        return False, [], family
    if not _status_decisive(finding.status):
        return False, [], family

    pq = (finding.policy_quote or "").strip()
    cq = (finding.contract_quote or "").strip()
    pack = _TOPIC_PACKS.get(family, _TOPIC_PACKS["general"])
    need_hits = _keyword_hit(pq, pack["need"])
    bad_hits = _keyword_hit(pq, pack["bad"])
    reasons: list[str] = []

    # True-rescue protect: DSR with need hits always passes (even if C).
    if family == "data_subject" and need_hits:
        return False, [], family

    if not pq:
        return True, ["empty_policy_quote"], family

    if _quote_has_marketing(pq):
        return True, ["marketing_policy_quote"], family

    if cq and _norm(pq) == _norm(cq):
        return True, ["policy_quote_equals_contract_quote"], family

    if cq and _norm(pq)[:80] == _norm(cq)[:80] and len(pq) > 40:
        return True, ["policy_quote_mirrors_contract_prefix"], family

    # Notices special-case (H0 suspect → runtime fail).
    if family == "notices":
        cq_n = _norm(cq + " " + str(finding.rationale or ""))
        pq_n = _norm(pq)
        dmca_shaped = any(
            x in pq_n for x in ("copyright", "dmca", "violates your copyright")
        )
        notice_duty = any(
            x in cq_n for x in ("notice", "notify", "notices under", "20.5")
        )
        copyright_duty = any(x in cq_n for x in ("copyright", "dmca", "takedown"))
        if dmca_shaped and notice_duty and not copyright_duty:
            return True, ["dmca_quote_for_general_notices_duty"], family
        # v1: notices fail only via DMCA special-case / marketing / mirror / empty
        return False, [], family

    # general: marketing / mirror / empty only (already handled).
    if family == "general":
        if bad_hits:
            return True, ["general_marketing_or_bad_markers"], family
        return False, [], family

    if family in _NEED_MISS_FAMILIES and pack["need"] and not need_hits:
        reasons.append(f"{family}_quote_missing_topic_keywords")
        return True, reasons, family

    if bad_hits:
        reasons.append(f"{family}_bad_keyword_hits")
        return True, reasons, family

    return False, [], family


def _downgrade_finding(
    finding: ComplianceFinding,
    *,
    reasons: list[str],
    family: str,
) -> ComplianceFinding:
    rationale = finding.rationale or ""
    if _SUFFIX not in rationale:
        rationale = f"{rationale}{_SUFFIX}"
    meta = dict(finding.metadata or {})
    prior = (
        finding.status.value
        if isinstance(finding.status, ComplianceStatus)
        else str(finding.status)
    )
    meta["h2_policy_quote_topic_fail"] = True
    meta["h2_fail_reasons"] = list(reasons)
    meta["h2_topic_family"] = family
    meta["prior_status"] = prior
    return finding.model_copy(
        update={
            "status": ComplianceStatus.INCONCLUSIVE,
            "severity": Severity.INFO,
            "rationale": rationale,
            "grounded": False,
            "metadata": meta,
            # Keep policy_quote / contract_quote unchanged.
        }
    )


def apply_policy_quote_topic_guard(
    findings: list[ComplianceFinding],
    *,
    counter_only: bool = False,
) -> tuple[list[ComplianceFinding], dict[str, int]]:
    """Detect (and optionally INC-downgrade) off-topic policy quotes."""
    detected = 0
    downgraded = 0
    result: list[ComplianceFinding] = []
    for finding in findings:
        mismatch, reasons, family = policy_quote_topic_mismatch(finding)
        if not mismatch:
            result.append(finding)
            continue
        detected += 1
        if counter_only:
            result.append(finding)
            continue
        result.append(
            _downgrade_finding(finding, reasons=reasons, family=family)
        )
        downgraded += 1
    return result, {
        "h2_policy_quote_topic_detected": detected,
        "h2_policy_quote_topic_downgraded": downgraded,
        "h2_policy_quote_topic_counter_only_hits": detected if counter_only else 0,
    }


def apply_policy_quote_topic_guard_stats(
    findings: list[ComplianceFinding],
    *,
    enabled: bool,
    counter_only: bool = False,
) -> tuple[list[ComplianceFinding], dict[str, Any]]:
    """No-op when disabled."""
    empty: dict[str, Any] = {
        "h2_policy_quote_topic_detected": 0,
        "h2_policy_quote_topic_downgraded": 0,
        "h2_policy_quote_topic_counter_only_hits": 0,
    }
    if not enabled:
        return findings, empty
    return apply_policy_quote_topic_guard(findings, counter_only=counter_only)
