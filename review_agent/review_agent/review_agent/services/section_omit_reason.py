"""Section omit-reason observability + Xec §10 hit/skip forensic helpers (A0/A0b).

Production-safe: read-only labeling. Does not change compare verdicts.
"""

from __future__ import annotations

from typing import Any, Literal

from review_agent.services.obligation_boilerplate import (
    HARD_BOILERPLATE_TITLE_TOKENS,
    SOFT_BOILERPLATE_TITLE_TOKENS,
    infer_boilerplate_title_token,
)
from review_agent.services.section_gap_status import (
    is_boilerplate_title_text,
    normalize_section_title,
)

LegalMateriality = Literal["hard", "soft", "substantive"]
OmitReason = Literal[
    "boilerplate_hard_skip",
    "boilerplate_soft_pending_counsel",
    "no_hits",
    "incompatible_policy_family",
    "recovery_promoted_unrecovered",
    "pipeline_omit_unspecified",
    "compared",
]
DecisionBucket = Literal[
    "keep_skip_hard",
    "counsel_triage_soft",
    "ok_compared",
    "content_playbook",
    "enqueue_bug_candidate",
    "a2_force_compare_candidate",
]


def parse_soft_compare_type_allowlist(raw: str | None) -> frozenset[str]:
    """Normalize comma/space-separated type tokens (not exact titles)."""
    text = str(raw or "").strip().lower()
    if not text:
        return frozenset()
    parts = []
    for chunk in text.replace(";", ",").split(","):
        token = chunk.strip().replace("-", "_").replace(" ", "_")
        if token:
            parts.append(token)
    return frozenset(parts)


def legal_materiality_for_title(
    title: str,
    *,
    text: str = "",
    obligation_type: str = "",
) -> LegalMateriality:
    """Classify hard vs soft boilerplate vs substantive for triage (DA-1)."""
    otype = (obligation_type or "").strip().lower().replace("-", "_").replace(" ", "_")
    token = otype or infer_boilerplate_title_token(title)
    if token in SOFT_BOILERPLATE_TITLE_TOKENS:
        return "soft"
    if token in HARD_BOILERPLATE_TITLE_TOKENS:
        return "hard"
    if is_boilerplate_title_text(title, text):
        # Title matched boilerplate regex but not mapped → treat hard (fail closed).
        return "hard"
    return "substantive"


def soft_type_allowlisted(
    title: str,
    *,
    settings_allowlist: str,
    enabled: bool,
    obligation_type: str = "",
) -> bool:
    """True when A2 soft-type allowlist is ON and this title's type is listed."""
    if not enabled:
        return False
    allowed = parse_soft_compare_type_allowlist(settings_allowlist)
    if not allowed:
        return False
    otype = (obligation_type or "").strip().lower().replace("-", "_").replace(" ", "_")
    token = otype or infer_boilerplate_title_token(title)
    return bool(token) and token in allowed and token in SOFT_BOILERPLATE_TITLE_TOKENS


def resolve_omit_reason(
    *,
    section_id: str,
    title: str,
    compared: bool,
    policy_hit_count: int,
    classify_warning: str = "",
    skipped_reason: str = "",
    substantive_meta: bool | None = None,
    finding_sources: list[str] | None = None,
    finding_rationales: list[str] | None = None,
    recovery_promoted_ids: set[str] | None = None,
) -> OmitReason:
    """Terminal omit/compare reason for coverage stats (no verdict change)."""
    if compared:
        return "compared"

    warning = (classify_warning or "").strip().lower()
    skipped = (skipped_reason or "").strip().lower()
    boilerplate_signal = (
        warning == "boilerplate_skip"
        or skipped == "boilerplate"
        or substantive_meta is False
        or is_boilerplate_title_text(title, "")
    )
    materiality = legal_materiality_for_title(title)
    if boilerplate_signal:
        if materiality == "soft":
            return "boilerplate_soft_pending_counsel"
        return "boilerplate_hard_skip"

    rationales = " ".join(finding_rationales or []).lower()
    if "incompatible_policy_family" in rationales or "off-topic" in rationales:
        return "incompatible_policy_family"

    if policy_hit_count <= 0:
        return "no_hits"

    promoted = recovery_promoted_ids or set()
    if str(section_id) in promoted:
        return "recovery_promoted_unrecovered"

    sources = {str(s or "") for s in (finding_sources or [])}
    if sources and sources <= {"obligation_ipc"}:
        # Hit-backed but only obligation_ipc stub — still unspecified pipeline omit.
        return "pipeline_omit_unspecified"

    return "pipeline_omit_unspecified"


def decision_bucket_for_row(
    *,
    omit_reason: OmitReason,
    materiality: LegalMateriality,
    compared: bool,
    policy_hit_count: int,
    recovery_promoted: bool,
    all_hits_incompatible: bool,
) -> DecisionBucket:
    if compared:
        return "ok_compared"
    if omit_reason == "boilerplate_hard_skip" or materiality == "hard":
        return "keep_skip_hard"
    if omit_reason == "boilerplate_soft_pending_counsel" or materiality == "soft":
        if (
            policy_hit_count >= 1
            and not all_hits_incompatible
            and recovery_promoted
        ):
            return "a2_force_compare_candidate"
        return "counsel_triage_soft"
    if policy_hit_count <= 0 or omit_reason == "no_hits":
        return "content_playbook"
    if (
        policy_hit_count >= 1
        and materiality == "substantive"
        and not all_hits_incompatible
        and (recovery_promoted or omit_reason == "pipeline_omit_unspecified")
    ):
        return "enqueue_bug_candidate"
    if omit_reason == "incompatible_policy_family":
        return "content_playbook"
    return "counsel_triage_soft"


def build_section_omit_reason_map(
    *,
    omitted_ids: list[str],
    section_title_by_id: dict[str, str],
    retrieval_by_id: dict[str, dict[str, Any]],
    findings_by_section: dict[str, list[dict[str, Any]]],
    recovery_promoted_ids: set[str] | None = None,
    compared_ids: set[str] | None = None,
) -> dict[str, dict[str, Any]]:
    """Build section_omit_reasons for section_coverage / compliance_stats."""
    compared = compared_ids or set()
    promoted = recovery_promoted_ids or set()
    out: dict[str, dict[str, Any]] = {}
    for sid in omitted_ids:
        sid_s = str(sid).strip()
        if not sid_s:
            continue
        title = section_title_by_id.get(sid_s) or sid_s
        row = retrieval_by_id.get(sid_s) or {}
        meta = row.get("retrieval_meta") if isinstance(row.get("retrieval_meta"), dict) else {}
        hit_count = int(row.get("hit_count") or len(row.get("hits") or []) or 0)
        findings = findings_by_section.get(sid_s) or []
        sources = [str((f.get("metadata") or {}).get("source") or "") for f in findings]
        rationales = [str(f.get("rationale") or "") for f in findings]
        reason = resolve_omit_reason(
            section_id=sid_s,
            title=title,
            compared=sid_s in compared,
            policy_hit_count=hit_count,
            classify_warning=str(meta.get("classify_warning") or ""),
            skipped_reason=str(meta.get("skipped_reason") or ""),
            substantive_meta=(
                bool(meta["substantive"]) if "substantive" in meta else None
            ),
            finding_sources=sources,
            finding_rationales=rationales,
            recovery_promoted_ids=promoted,
        )
        materiality = legal_materiality_for_title(title)
        out[sid_s] = {
            "omit_reason": reason,
            "legal_materiality": materiality,
            "title": title,
            "normalized_title": normalize_section_title(title),
            "title_token": infer_boilerplate_title_token(title) or "",
            "policy_hit_count": hit_count,
            "classify_warning": str(meta.get("classify_warning") or ""),
            "skipped_reason": str(meta.get("skipped_reason") or ""),
            "recovery_promoted": sid_s in promoted,
        }
    return out


def format_omit_reason_summary_line(
    omit_map: dict[str, dict[str, Any]],
    *,
    cap: int = 12,
) -> str | None:
    """Ops-facing line so intentional boilerplate omit is not read as eng failure (DA-8)."""
    if not omit_map:
        return None
    hard: list[str] = []
    soft: list[str] = []
    other: list[str] = []
    for sid, row in omit_map.items():
        reason = str(row.get("omit_reason") or "")
        if reason == "boilerplate_hard_skip":
            hard.append(sid)
        elif reason == "boilerplate_soft_pending_counsel":
            soft.append(sid)
        else:
            other.append(sid)

    parts: list[str] = []
    if hard:
        shown = hard[:cap]
        extra = len(hard) - len(shown)
        bit = ", ".join(f"`{s}`" for s in shown)
        if extra > 0:
            bit = f"{bit}; +{extra} more"
        parts.append(f"Omitted as hard boilerplate: {bit} ({len(hard)} total)")
    if soft:
        shown = soft[:cap]
        extra = len(soft) - len(shown)
        bit = ", ".join(f"`{s}`" for s in shown)
        if extra > 0:
            bit = f"{bit}; +{extra} more"
        parts.append(
            f"Omitted as soft boilerplate (counsel triage): {bit} ({len(soft)} total)"
        )
    if other:
        shown = other[:cap]
        extra = len(other) - len(shown)
        bit = ", ".join(f"`{s}`" for s in shown)
        if extra > 0:
            bit = f"{bit}; +{extra} more"
        parts.append(f"Sections without section compare (other): {bit} ({len(other)} total)")
    return ". ".join(parts) + "." if parts else None


def build_hit_vs_skip_row(
    *,
    section_id: str,
    title: str,
    retrieval_row: dict[str, Any] | None,
    compared: bool,
    compare_item_count: int,
    findings: list[dict[str, Any]],
    recovery_promoted: bool,
    recovery_eligible: bool,
) -> dict[str, Any]:
    """One A0 matrix row for a section (typically §10.x)."""
    row = retrieval_row or {}
    meta = row.get("retrieval_meta") if isinstance(row.get("retrieval_meta"), dict) else {}
    hits = list(row.get("hits") or [])
    hit_count = int(row.get("hit_count") or len(hits) or 0)
    rejected = int(meta.get("rejected_incompatible_family") or 0)
    # Heuristic: if all retained hits were cleared as incompatible, meta may record rejects.
    all_incompatible = hit_count == 0 and rejected > 0
    if hit_count > 0 and rejected > 0 and rejected >= hit_count:
        # Rejects counted separately from retained hits — not all-incompatible.
        all_incompatible = False
    rationales = [str(f.get("rationale") or "") for f in findings]
    if any("incompatible_policy_family" in r.lower() for r in rationales):
        all_incompatible = True

    sources = sorted(
        {
            str((f.get("metadata") or {}).get("source") or "(none)")
            for f in findings
        }
    )
    non_ipc = [
        {
            "status": f.get("status"),
            "source": (f.get("metadata") or {}).get("source"),
            "dimension_label": f.get("dimension_label"),
        }
        for f in findings
        if str((f.get("metadata") or {}).get("source") or "") != "obligation_ipc"
    ]
    materiality = legal_materiality_for_title(title)
    omit_reason = resolve_omit_reason(
        section_id=section_id,
        title=title,
        compared=compared,
        policy_hit_count=hit_count,
        classify_warning=str(meta.get("classify_warning") or ""),
        skipped_reason=str(meta.get("skipped_reason") or ""),
        substantive_meta=(bool(meta["substantive"]) if "substantive" in meta else None),
        finding_sources=[
            str((f.get("metadata") or {}).get("source") or "") for f in findings
        ],
        finding_rationales=rationales,
        recovery_promoted_ids={section_id} if recovery_promoted else set(),
    )
    bucket = decision_bucket_for_row(
        omit_reason=omit_reason,
        materiality=materiality,
        compared=compared,
        policy_hit_count=hit_count,
        recovery_promoted=recovery_promoted,
        all_hits_incompatible=all_incompatible,
    )
    terminal_path = "compared" if compared else omit_reason
    return {
        "section_id": section_id,
        "title": title,
        "normalized_title": normalize_section_title(title),
        "title_token": infer_boilerplate_title_token(title) or "",
        "legal_materiality": materiality,
        "categories": list(row.get("categories") or []),
        "policy_hit_count": hit_count,
        "rejected_incompatible_family": rejected,
        "all_hits_incompatible": all_incompatible,
        "classify_warning": str(meta.get("classify_warning") or ""),
        "skipped_reason": str(meta.get("skipped_reason") or ""),
        "substantive_meta": meta.get("substantive"),
        "compared": compared,
        "compare_item_count": compare_item_count,
        "finding_sources": sources,
        "non_ipc_findings": non_ipc,
        "obligation_ipc_only": bool(findings)
        and all(
            str((f.get("metadata") or {}).get("source") or "") == "obligation_ipc"
            for f in findings
        ),
        "recovery_promoted": recovery_promoted,
        "recovery_eligible": recovery_eligible,
        "omit_reason": omit_reason,
        "terminal_path": terminal_path,
        "decision_bucket": bucket,
        "enqueue_bug_candidate": bucket == "enqueue_bug_candidate",
        "a2_force_compare_candidate": bucket == "a2_force_compare_candidate",
    }
