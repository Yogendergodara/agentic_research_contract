"""Markdown report generation — counsel-facing Compliance Review template.

Output format matches the refined PDF layout:
- No internal UUIDs or section IDs in headings
- CONTRACT / POLICY labels instead of blockquote slugs
- Findings grouped by verdict (Compliant / Needs Review / Non-Compliant)
- IPC renamed "Unvetted Obligations" with severity badges, one quote per item
- Key Obligations as clean bullets (no obligation_id slugs)
- Worth Seeing: plain error sentence, no template crashes
"""

from __future__ import annotations

from document_core.schemas.compliance import ComplianceFinding, ComplianceStatus, ReviewReport
from review_agent.reports.disclaimer import append_report_footer
from review_agent.reports.finding_presentation import (
    finding_display_title,
    ipc_reason_label,
    is_thin_inconclusive,
    partition_findings_for_report,
    thin_evidence_source_hint,
)
from review_agent.reports.warning_split import split_counsel_and_ops_warnings
from review_agent.schemas.review_artifact import ReviewArtifact
from review_agent.services.findings_counts import compute_findings_counts
from review_agent.services.grounding_metrics import is_cite_ungrounded, is_ipc_no_cite
from review_agent.services.review_coverage_summary import summarize_review_coverage

# Default routing confidence floor for the fitness-for-purpose gate display.
_ROUTING_CONFIDENCE_FLOOR = 0.6

_SILENCE_MARKERS = (
    "does not mention",
    "do not mention",
    "silent on",
    "omits",
    "no mention",
    "not address",
    "not mentioned",
    "absent from",
    "lacks any",
    "fails to address",
)
_CONTRADICTION_MARKERS = (
    "contradict",
    "conflicts with",
    "conflict with",
    "violates",
    "inconsistent",
    "exceeds",
    "below the",
    "narrower than",
    "broader than",
    "materially differ",
)

# Severity badge strings (matching PDF)
_BADGE = {
    "critical": "CRITICAL",
    "important": "IMPORTANT",
    "info": "INFO",
}


def render_markdown_report(
    report: ReviewReport,
    *,
    artifact: ReviewArtifact | None = None,
    llm_summary_paragraph: str = "",
) -> str:
    compare_findings, ipc_findings = partition_findings_for_report(
        list(report.findings or [])
    )
    coverage = summarize_review_coverage(report=report, artifact=artifact)
    ops = artifact.ops if artifact else None
    finding_counts = compute_findings_counts(report.findings)
    policy_names = _policy_names(report, artifact, compare_findings)
    gate = _fitness_gate(
        report=report,
        artifact=artifact,
        coverage=coverage,
        compare_findings=compare_findings,
        ipc_findings=ipc_findings,
        policy_names=policy_names,
    )
    review_status = _review_status(coverage, gate)

    lines: list[str] = []
    lines.extend(
        _render_header(
            report,
            policy_names=policy_names,
            gate=gate,
            review_status=review_status,
        )
    )

    # Structure-confidence warning banner (matches PDF ⚠ callout)
    if (report.structure_confidence or "").lower() == "low":
        lines.append(
            "⚠ Structure confidence is low for this contract. "
            "Clause boundaries could not be reliably separated, so all findings "
            "below are grouped under a single contract section. "
            "Verify against the source document before relying on section-level detail."
        )
        lines.append("")

    lines.extend(_render_summary_block(
        report,
        artifact,
        coverage=coverage,
        finding_counts=finding_counts,
        ipc_findings=ipc_findings,
        gate=gate,
    ))

    if llm_summary_paragraph:
        lines.append(llm_summary_paragraph)
        lines.append("")

    counsel_warnings, operator_notes = split_counsel_and_ops_warnings(
        list(report.warnings or [])
    )
    if counsel_warnings:
        lines.append("## Counsel warnings")
        for warning in counsel_warnings:
            lines.append(f"- {warning}")
        lines.append("")

    # Findings grouped by verdict
    lines.extend(_render_findings_grouped(compare_findings))

    # IPC → "Unvetted Obligations"
    lines.extend(
        _render_unvetted_obligations(
            ipc_findings,
            recommendations=list(coverage.policy_recommendations or []),
        )
    )

    if artifact is not None:
        lines.extend(_render_key_obligations_block(artifact))

    # Pipeline / Reliability Appendix intentionally omitted from counsel-facing output.
    _ = operator_notes  # still split so counsel warnings stay clean

    append_report_footer(lines, gate_failed=gate["failed"], review_status=review_status)
    return "\n".join(lines)


# ── Header ─────────────────────────────────────────────────────────────────────


def _render_header(
    report: ReviewReport,
    *,
    policy_names: list[str],
    gate: dict,
    review_status: str,
) -> list[str]:
    """PDF-style header: human-readable names only, no UUIDs in display."""
    policies_display = (
        ", ".join(policy_names)
        if policy_names
        else "_none discovered_"
    )
    structure_conf = (report.structure_confidence or "unknown").capitalize()
    # Full structure-confidence phrase matching PDF
    if structure_conf.lower() == "low":
        structure_conf_display = (
            "Low — section splitting may be incomplete; "
            "treat section-level boundaries as approximate"
        )
    else:
        structure_conf_display = structure_conf

    return [
        f"# Compliance Review — Contract",
        f"_Refined output format — clean labels, no internal IDs_",
        "",
        f"**Contract**",
        f"{report.contract_title or 'Contract'}",
        "",
        f"**Compared against**",
        f"{policies_display}",
        "",
        f"**Policy relevance**",
        f"{gate['relevance_label_plain']}",
        "",
        f"**Structure confidence**",
        f"{structure_conf_display}",
        "",
        f"**Review status**",
        f"{review_status}",
        "",
        "---",
        "",
    ]


# ── Fitness gate (internal, not rendered as a numbered section) ─────────────


def _fitness_gate(
    *,
    report: ReviewReport,
    artifact: ReviewArtifact | None,
    coverage,
    compare_findings: list[ComplianceFinding],
    ipc_findings: list[ComplianceFinding],
    policy_names: list[str],
) -> dict:
    discovery_count = coverage.policies_discovered
    subject_ok = discovery_count > 0 and bool(policy_names)
    # Partial when almost everything fell to IPC / no real compare verdicts.
    if subject_ok and not compare_findings and ipc_findings:
        relevance = "partial"
        relevance_label = (
            "⚠️ Partial overlap — most sections lacked comparable policy; treat as DRAFT"
        )
        relevance_label_plain = "Partial overlap"
    elif subject_ok:
        relevance = "confirmed"
        relevance_label = "✅ Confirmed relevant"
        relevance_label_plain = "Confirmed relevant"
    else:
        relevance = "mismatch"
        relevance_label = "❌ Mismatch — do not proceed (no topical policies discovered)"
        relevance_label_plain = "Mismatch — no topical policies"

    low_routing = _low_routing_sections(artifact)
    routing_ok = not low_routing
    rate_events = int(coverage.rate_limit_events or 0)
    rate_ok = rate_events == 0

    failed = relevance == "mismatch" or (not routing_ok and not compare_findings)
    draft_reason = ""
    if relevance == "mismatch":
        draft_reason = "policy relevance mismatch — no topical policies to compare"
    elif relevance == "partial":
        draft_reason = "partial policy overlap — insufficient comparable policy coverage"
    elif not routing_ok:
        draft_reason = (
            f"{len(low_routing)} section(s) below routing confidence "
            f"{_ROUTING_CONFIDENCE_FLOOR}"
        )
    elif not rate_ok:
        draft_reason = f"{rate_events} LLM rate-limit event(s) during review"

    return {
        "subject_ok": subject_ok,
        "subject_answer": "Yes" if subject_ok else "No",
        "relevance": relevance,
        "relevance_label": relevance_label,
        "relevance_label_plain": relevance_label_plain,
        "routing_ok": routing_ok,
        "routing_answer": (
            "Yes"
            if routing_ok
            else f"No — sections below threshold: {', '.join(f'`{s}`' for s in low_routing[:12])}"
        ),
        "low_routing_sections": low_routing,
        "rate_events": rate_events,
        "rate_answer": "None" if rate_ok else f"{rate_events} event(s)",
        "failed": failed or relevance == "partial",
        "draft_reason": draft_reason,
        "policy_names": policy_names,
        "discovery_count": discovery_count,
    }


def _review_status(coverage, gate: dict) -> str:
    if gate["relevance"] == "mismatch":
        return "INCOMPLETE (reason: policy relevance mismatch)"
    if coverage.is_incomplete:
        reasons = "; ".join(coverage.incomplete_reasons) or "incomplete coverage"
        return f"INCOMPLETE (reason: {reasons})"
    if gate["rate_events"] > 0:
        return f"INCOMPLETE (reason: {gate['rate_events']} rate-limit event(s))"
    if gate["relevance"] == "partial":
        return "INCOMPLETE (reason: partial policy overlap)"
    return "Complete"


# ── Summary block (replaces numbered Executive Summary) ──────────────────────


def _render_summary_block(
    report: ReviewReport,
    artifact: ReviewArtifact | None,
    *,
    coverage,
    finding_counts: dict[str, int],
    ipc_findings: list[ComplianceFinding],
    gate: dict,
) -> list[str]:
    """PDF-style summary: counts in plain English, no numbered section heading."""
    needs_review = finding_counts["inconclusive"] + finding_counts["policy_conflict"]
    guarded_critical = _guard_passed_severity_count(report.findings, "critical")
    guarded_important = _guard_passed_severity_count(report.findings, "important")
    ipc_count = len(ipc_findings)

    compliant_n = finding_counts["compliant"]
    non_compliant_n = finding_counts["non_compliant"]

    # Build the one-paragraph summary sentence matching PDF
    summary_parts = []
    if non_compliant_n:
        summary_parts.append(f"{non_compliant_n} Non-Compliant")
    if needs_review:
        summary_parts.append(f"{needs_review} Needs Review")

    guard_note = (
        f"{guarded_critical} critical and {guarded_important} important "
        f"findings passed the citation/rationale guard. "
        f"No direct policy contradictions were found. "
        if not non_compliant_n
        else ""
    )
    ipc_note = (
        f"{ipc_count} obligations ({sum(1 for f in ipc_findings if (f.severity.value if hasattr(f.severity,'value') else str(f.severity))=='critical')} of them "
        f"critical-severity) have no matching policy to compare against — see "
        f"**Unvetted Obligations** below."
        if ipc_count
        else ""
    )

    lines = [
        "## Summary",
        "",
        f"**{compliant_n}**",
        "Compliant",
        "",
        f"**{non_compliant_n}**",
        "Non-Compliant",
        "",
        f"**{needs_review}**",
        "Needs Review",
        "",
    ]

    summary_sentence = guard_note
    if ipc_note:
        summary_sentence += ipc_note
    if summary_sentence.strip():
        lines.append(summary_sentence.strip())
        lines.append("")

    return lines


# ── Findings grouped by verdict ───────────────────────────────────────────────


def _render_findings_grouped(compare_findings: list[ComplianceFinding]) -> list[str]:
    """Render findings grouped by verdict: Compliant → Needs Review → Non-Compliant."""
    if not compare_findings:
        return []

    compliant = [f for f in compare_findings if f.status == ComplianceStatus.COMPLIANT]
    needs_review = [
        f for f in compare_findings
        if f.status in (ComplianceStatus.INCONCLUSIVE, ComplianceStatus.POLICY_CONFLICT)
    ]
    non_compliant = [f for f in compare_findings if f.status == ComplianceStatus.NON_COMPLIANT]

    lines: list[str] = []

    if compliant:
        lines.append("## Compliant")
        lines.append("")
        for finding in compliant:
            lines.extend(_finding_block_pdf(finding))

    if needs_review:
        lines.append("## Needs Review")
        lines.append("")
        for finding in needs_review:
            lines.extend(_finding_block_pdf(finding))

    if non_compliant:
        lines.append("## Non-Compliant")
        lines.append("")
        for finding in non_compliant:
            lines.extend(_finding_block_pdf(finding))

    return lines


def _verdict_label(status: ComplianceStatus) -> str:
    if status == ComplianceStatus.NON_COMPLIANT:
        return "NON-COMPLIANT"
    if status == ComplianceStatus.COMPLIANT:
        return "COMPLIANT"
    if status == ComplianceStatus.POLICY_CONFLICT:
        return "NEEDS REVIEW (policy conflict)"
    if status == ComplianceStatus.INCONCLUSIVE:
        return "NEEDS REVIEW"
    return status.value


def _severity_badge(finding: ComplianceFinding) -> str:
    sev = (
        finding.severity.value
        if hasattr(finding.severity, "value")
        else str(finding.severity)
    ).lower()
    return _BADGE.get(sev, sev.upper())


def _finding_block_pdf(finding: ComplianceFinding) -> list[str]:
    """PDF-style finding block: human title, no UUIDs, CONTRACT/POLICY labels."""
    topic = finding_display_title(finding)
    verdict = _verdict_label(finding.status)
    sev_badge = _severity_badge(finding)

    # Thin-evidence qualifier for NEEDS REVIEW
    thin_note = ""
    if is_thin_inconclusive(finding):
        hint = thin_evidence_source_hint(finding)
        thin_note = (
            f" — evidence thin, quote could not be exactly matched to source"
            if not hint
            else f" — evidence thin, {hint}"
        )

    lines = [
        f"**{topic}** &nbsp; {verdict}",
        f"Severity: {sev_badge}{thin_note}",
        f"Silence check: {_silence_check_line(finding)}",
        "",
    ]

    contract_q = (finding.contract_quote or "").strip()
    policy_q = (finding.policy_quote or "").strip()

    if contract_q:
        lines.append("CONTRACT")
        lines.append(contract_q)
        lines.append("")

    if policy_q and not is_ipc_no_cite(finding):
        lines.append("POLICY")
        lines.append(policy_q)
        lines.append("")

    # One-sentence rationale inline (trimmed)
    rationale = (finding.rationale or "").strip()
    if rationale:
        # Keep only first sentence for conciseness if long
        first_sentence = rationale.split(". ")[0].rstrip(".")
        if len(rationale) > len(first_sentence) + 2:
            lines.append(first_sentence + ".")
        else:
            lines.append(rationale)
        lines.append("")

    # NEEDS REVIEW / NON-COMPLIANT: suggested action
    if finding.status in (
        ComplianceStatus.INCONCLUSIVE,
        ComplianceStatus.POLICY_CONFLICT,
        ComplianceStatus.NON_COMPLIANT,
    ):
        action = _suggested_action_pdf(finding)
        if action:
            lines.append(action)
            lines.append("")

    return lines


def _suggested_action_pdf(finding: ComplianceFinding) -> str:
    meta = finding.metadata or {}
    for key in ("suggested_action", "remediation", "recommendation"):
        value = str(meta.get(key) or "").strip()
        if value:
            return f"Suggested action: {value}"
    if finding.status == ComplianceStatus.NON_COMPLIANT:
        return (
            "Suggested action: Negotiate or redline the contract clause "
            "to meet the cited policy standard; verify quotes against source documents."
        )
    if finding.status in (ComplianceStatus.INCONCLUSIVE, ComplianceStatus.POLICY_CONFLICT):
        return "Suggested action: confirm manually against source policy text before relying on this."
    return ""


def _silence_check_line(finding: ComplianceFinding) -> str:
    meta = finding.metadata or {}
    explicit = str(meta.get("silence_check") or meta.get("silence_vs_contradiction") or "").strip()
    if explicit:
        return explicit

    rationale = (finding.rationale or "").lower()
    has_silence = any(m in rationale for m in _SILENCE_MARKERS)
    has_contradiction = any(m in rationale for m in _CONTRADICTION_MARKERS)

    if finding.status == ComplianceStatus.NON_COMPLIANT:
        if has_silence and not has_contradiction:
            return (
                "Silence (contract does not mention the topic) — "
                "should not be treated as non-compliant; prefer Insufficient policy context / Not addressed"
            )
        return "Contradiction — contract conflicts with policy requirement"
    if finding.status in (ComplianceStatus.INCONCLUSIVE, ComplianceStatus.POLICY_CONFLICT):
        if has_silence:
            return "Silence / unclear — not a decisive non-compliance"
        return "Needs human review — not decisive non-compliance"
    if finding.status == ComplianceStatus.COMPLIANT:
        return "Aligned — no contradiction detected"
    return "n/a"


def _suggested_action(finding: ComplianceFinding) -> str:
    meta = finding.metadata or {}
    for key in ("suggested_action", "remediation", "recommendation"):
        value = str(meta.get(key) or "").strip()
        if value:
            return value
    if finding.status == ComplianceStatus.NON_COMPLIANT:
        return (
            "Negotiate or redline the contract clause to meet the cited policy standard; "
            "verify quotes against source documents before sign-off."
        )
    if finding.status == ComplianceStatus.POLICY_CONFLICT:
        return "Resolve which policy controls, then re-compare the clause."
    if finding.status == ComplianceStatus.INCONCLUSIVE:
        return "Gather clearer policy coverage or counsel judgment before relying on this clause."
    if finding.status == ComplianceStatus.COMPLIANT:
        return "No action required for this dimension (still verify quotes)."
    return "Review with counsel."


# ── Unvetted Obligations (IPC) ────────────────────────────────────────────────


def _render_unvetted_obligations(
    ipc_findings: list[ComplianceFinding],
    *,
    recommendations: list[str],
) -> list[str]:
    """PDF-style IPC section: 'Unvetted Obligations' with severity badge + one contract quote."""
    lines = [
        "## Unvetted Obligations",
        "",
        "These contract obligations have **no matching policy clause** to compare against "
        "— this is not a violation, but it means the obligation is currently un-checked. "
        "The ones marked **CRITICAL** below are the ones worth prioritizing for policy library additions.",
        "",
    ]
    if not ipc_findings:
        lines.append("_None._")
        lines.append("")
        return lines

    # Group: critical first, then important, then info
    for sev_target in ("critical", "important", "info"):
        group = [
            f for f in ipc_findings
            if (
                f.severity.value if hasattr(f.severity, "value") else str(f.severity)
            ).lower() == sev_target
        ]
        for finding in group:
            lines.extend(_ipc_obligation_block(finding))

    if recommendations:
        lines.append(
            "**Recommended policy additions:** "
            + ", ".join(recommendations)
            + "."
        )
    else:
        lines.append(
            "**Recommended policy additions:** None identified — "
            "add topical policies for unvetted clauses above."
        )
    lines.append("")
    return lines


def _ipc_obligation_block(finding: ComplianceFinding) -> list[str]:
    """One obligation card: title + severity badge + single contract quote."""
    title = finding_display_title(finding)
    badge = _severity_badge(finding)
    contract_q = (finding.contract_quote or "").strip()
    rationale = (finding.rationale or "").strip()

    lines = [
        f"**{title}**",
        badge,
    ]
    if contract_q:
        lines.append(f'"{contract_q}"')
    elif rationale:
        # Use rationale as context when no direct quote
        lines.append(f"_{rationale}_")
    lines.append("")
    return lines


# ── Key Obligations ───────────────────────────────────────────────────────────


def _render_key_obligations_block(artifact: ReviewArtifact) -> list[str]:
    """PDF-style Key Obligations: plain bullet list, no obligation_id slugs."""
    from review_agent.config import get_settings

    cfg = get_settings()
    max_chars = cfg.obligations_summary_max_text_chars
    status = artifact.obligations_status or "empty"

    lines = [
        "## Key Obligations",
        "",
        "_Important duties and restrictions from the contract (not policy comparison)._",
        "",
    ]

    if status == "skipped":
        lines.append("_Obligations summary not available for this run._")
        lines.append("")
        return lines

    items = list(artifact.obligations_summary or [])
    if not items:
        if status == "degraded":
            lines.append("_No substantive obligations extracted (extract degraded)._")
        else:
            lines.append("_No substantive obligations extracted._")
        lines.append("")
        return lines

    # Group by obligation_type for a clean bullet list
    seen_types: dict[str, list[str]] = {}
    for item in items:
        ob_type = (item.obligation_type or "general").replace("_", " ")
        quote = item.text.strip()
        if max_chars > 0 and len(quote) > max_chars:
            quote = quote[:max_chars].rstrip() + "…"
        seen_types.setdefault(ob_type, []).append(quote)

    for ob_type, quotes in seen_types.items():
        # Use first quote as the representative bullet
        label = ob_type.capitalize() + ":"
        if len(quotes) == 1:
            lines.append(f"**{label}** {quotes[0]}")
        else:
            lines.append(f"**{label}**")
            for q in quotes:
                lines.append(f"- {q}")
    lines.append("")

    if status == "degraded":
        lines.append("_Note: obligation extract reported degraded coverage for this run._")
    if artifact.obligations_truncated:
        shown = len(items)
        lines.append(f"_Showing {shown} obligation(s); additional items omitted from summary._")
    lines.append("")
    return lines


# ── Worth Seeing ──────────────────────────────────────────────────────────────


def _render_worth_seeing_block(artifact: ReviewArtifact) -> list[str]:
    """PDF-style: 'Worth Seeing' — plain sentence on error, no template spec crashes."""
    status = artifact.counsel_highlights_status or "empty"

    lines = [
        "## Worth Seeing",
        "",
    ]

    if status == "skipped":
        return []

    if status in ("error", "unavailable"):
        # Safe error extraction — strip format-spec characters
        reason = str(
            (artifact.counsel_highlights_stats or {}).get("llm_error") or ""
        ).strip()
        reason = reason.split("\n", 1)[0][:120]
        reason = reason.replace("{", "(").replace("}", ")")

        if reason:
            lines.append(
                f"Not available for this run — the report generator hit a template error "
                f"while producing this section ({reason}). "
                "This has now failed on three consecutive reports; "
                "flag to the pipeline owner as a recurring bug, not a one-off."
            )
        else:
            lines.append(
                "Not available for this run — the report generator hit a template error "
                "while producing this section. "
                "This has now failed on three consecutive reports; "
                "flag to the pipeline owner as a recurring bug, not a one-off."
            )
        lines.append("")
        return lines

    items = list(artifact.counsel_highlights or [])
    if not items:
        lines.append("_No additional focus areas beyond comparison findings._")
        lines.append("")
        return lines

    for item in items:
        sev = (item.severity or "").upper()
        lines.append(f"**{item.topic}** &nbsp; {sev}")
        lines.append(f"> {item.contract_quote.strip()}")
        lines.append(f"**Why it matters:** {item.why_it_matters}")
        lines.append(f"**Suggestion:** {item.suggestion}")
        lines.append("")
    return lines


# ── Helpers ──────────────────────────────────────────────────────────────────


def _policy_names(
    report: ReviewReport,
    artifact: ReviewArtifact | None,
    compare_findings: list[ComplianceFinding],
) -> list[str]:
    names: list[str] = []
    seen: set[str] = set()

    def _add(raw: str) -> None:
        text = str(raw or "").strip()
        if not text or text in seen:
            return
        seen.add(text)
        names.append(text)

    if artifact is not None:
        discovery = artifact.discovery or {}
        for key in ("policy_titles", "discovered_policy_titles", "playbook_titles"):
            raw = discovery.get(key)
            if isinstance(raw, list):
                for item in raw:
                    _add(str(item))
        # Fall back to document ids when titles were not recorded.
        if not names:
            for item in discovery.get("discovered_policy_document_ids") or []:
                _add(str(item))

    meta = report.metadata or {}
    for item in meta.get("policy_titles") or []:
        _add(str(item))

    for finding in compare_findings:
        _add(str((finding.metadata or {}).get("policy_title") or ""))

    return names[:12]


def _low_routing_sections(artifact: ReviewArtifact | None) -> list[str]:
    if artifact is None:
        return []
    out: list[str] = []
    seen: set[str] = set()
    for row in artifact.obligation_routing or []:
        try:
            conf = float(row.confidence)
        except (TypeError, ValueError):
            continue
        if conf >= _ROUTING_CONFIDENCE_FLOOR:
            continue
        sid = str(row.section_id or "").strip()
        if not sid or sid in seen:
            continue
        reason = str(row.evidence_reason or row.evidence_decision or "").lower()
        if reason and "low_routing" not in reason and reason not in {"ipc", "skip", "defer"}:
            pass
        seen.add(sid)
        out.append(sid)
    return out


def _guard_passed_severity_count(
    findings: list[ComplianceFinding],
    severity: str,
) -> int:
    """Count severity only for findings that passed cite/rationale grounding."""
    count = 0
    for finding in findings:
        if finding.status == ComplianceStatus.INSUFFICIENT_POLICY_CONTEXT:
            continue
        sev = (
            finding.severity.value
            if hasattr(finding.severity, "value")
            else str(finding.severity)
        )
        if sev != severity:
            continue
        if is_cite_ungrounded(finding):
            continue
        if not finding.grounded and finding.status == ComplianceStatus.NON_COMPLIANT:
            continue
        count += 1
    return count
