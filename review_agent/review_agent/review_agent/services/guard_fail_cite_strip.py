"""C2 redesign — on guard fail for allowlisted sources, strip cites to IPC (DA-4).

Current Xec cite-ung residuals are validated-quote + guard_failed on
playbook_compare / obligation_compare. Leaving INCONCLUSIVE with quotes keeps
them in ungrounded_cite. Fail-closed strip clears quotes → ipc_no_cite.

Default OFF. Does not weaken the guard; only changes the post-fail exit.
"""

from __future__ import annotations

from document_core.schemas.compliance import (
    ComplianceFinding,
    ComplianceStatus,
    Severity,
)

_DEFAULT_SOURCES = frozenset({"playbook_compare", "obligation_compare"})
_SUFFIX = (
    " (Unsupported cite stripped after guard fail — claim not supported by quotes.)"
)


def parse_guard_fail_cite_strip_sources(raw: str) -> frozenset[str]:
    parts = [p.strip() for p in (raw or "").split(",")]
    return frozenset(p for p in parts if p)


def should_strip_guard_fail_cite(
    finding: ComplianceFinding,
    *,
    enabled: bool,
    sources: frozenset[str] | None = None,
) -> bool:
    if not enabled:
        return False
    allow = sources if sources is not None else _DEFAULT_SOURCES
    meta = finding.metadata or {}
    source = str(meta.get("source") or "").strip()
    if source not in allow:
        return False
    # Prefer stripping when a cite was claimed (validated or non-empty quotes).
    if meta.get("quote_validated_at_compare"):
        return True
    return bool((finding.contract_quote or "").strip() or (finding.policy_quote or "").strip())


def strip_guard_fail_to_ipc_no_cite(
    finding: ComplianceFinding,
    *,
    reason: str = "",
) -> ComplianceFinding:
    """DA-4 exit 2: IPC + empty quotes; record guard_failed for ops honesty."""
    meta = dict(finding.metadata or {})
    meta["guard_failed"] = True
    meta["prior_status"] = finding.status.value
    meta["unsupported_cite_stripped_to_ipc"] = True
    meta["grounding_skip_reason"] = "ipc_no_quote_claim"
    meta["cite_claim"] = False
    if reason:
        meta["guard_reason"] = reason[:500]
    rationale = finding.rationale or ""
    if _SUFFIX not in rationale:
        rationale = f"{rationale}{_SUFFIX}"
    return finding.model_copy(
        update={
            "status": ComplianceStatus.INSUFFICIENT_POLICY_CONTEXT,
            "severity": Severity.INFO,
            "contract_quote": "",
            "policy_quote": "",
            "grounded": False,
            "rationale": rationale,
            "metadata": meta,
        }
    )
