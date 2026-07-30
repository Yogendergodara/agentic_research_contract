"""Markdown report generation — counsel-facing Compliance Review template."""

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
    lines.extend(_render_fitness_gate(gate))
    lines.extend(
        _render_executive_summary(
            report,
            artifact,
            coverage=coverage,
            finding_counts=finding_counts,
            ipc_count=len(ipc_findings),
            gate=gate,
        )
    )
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

    lines.extend(_render_findings_section(compare_findings))
    lines.extend(
        _render_ipc_section(
            ipc_findings,
            recommendations=list(coverage.policy_recommendations or []),
        )
    )

    if artifact is not None:
        lines.extend(_render_worth_reviewing_block(artifact))
        lines.extend(_render_obligations_block(artifact))
    # Pipeline / Reliability Appendix intentionally omitted from counsel-facing output.
    _ = operator_notes  # still split so counsel warnings stay clean

    append_report_footer(lines, gate_failed=gate["failed"], review_status=review_status)
    return "\n".join(lines)


# ── Header + fitness ───────────────────────────────────────────────────────────


def _render_header(
    report: ReviewReport,
    *,
    policy_names: list[str],
    gate: dict,
    review_status: str,
) -> list[str]:
    policies = ", ".join(policy_names) if policy_names else "_none discovered_"
    return [
        f"# Compliance Review — {report.contract_title}",
        "",
        f"**Contract:** {report.contract_title} / `{report.contract_document_id}`",
        f"**Compared against:** {policies}",
        f"**Policy relevance check:** {gate['relevance_label']}",
        f"**Review status:** {review_status}",
        f"**Tenant:** {report.tenant_id}  ",
        f"**Structure confidence:** {report.structure_confidence}",
        "",
        "---",
        "",
    ]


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
    elif subject_ok:
        relevance = "confirmed"
        relevance_label = "✅ Confirmed relevant"
    else:
        relevance = "mismatch"
        relevance_label = "❌ Mismatch — do not proceed (no topical policies discovered)"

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


def _render_fitness_gate(gate: dict) -> list[str]:
    lines = [
        "## 0. Fitness-for-Purpose Gate",
        "",
        "Before treating findings as sign-off ready:",
        "",
        "| Check | Result |",
        "|---|---|",
        (
            "| Does the policy document govern the same subject matter as the contract? "
            "| {0} |"
        ).format(gate["subject_answer"]),
        (
            "| Minimum routing confidence met for sections compared? "
            f"(threshold ≥{_ROUTING_CONFIDENCE_FLOOR}) | {{0}} |"
        ).format(gate["routing_answer"]),
        (
            "| Any rate-limit / retry / degraded events during this run? | {0} |"
        ).format(gate["rate_answer"]),
        "",
    ]
    if gate["failed"] or gate["relevance"] == "partial":
        lines.append(
            f"**DRAFT / NOT FOR SIGN-OFF:** {gate['draft_reason'] or 'fitness gate failed'}."
        )
        lines.append("")
    return lines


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
    return "COMPLETE"


# ── Executive summary ────────────────────────────────────────────────────────


def _render_executive_summary(
    report: ReviewReport,
    artifact: ReviewArtifact | None,
    *,
    coverage,
    finding_counts: dict[str, int],
    ipc_count: int,
    gate: dict,
) -> list[str]:
    reviewable_count = coverage.sections_reviewable
    if not reviewable_count and artifact:
        reviewable_count = len(artifact.sections)
    elif not reviewable_count and report.metadata:
        reviewable_count = int(report.metadata.get("reviewable_section_count") or 0)

    needs_review = finding_counts["inconclusive"] + finding_counts["policy_conflict"]
    guarded_critical = _guard_passed_severity_count(report.findings, "critical")
    guarded_important = _guard_passed_severity_count(report.findings, "important")

    lines = [
        "## 1. Executive Summary",
        "",
        f"- Sections reviewed: **{coverage.sections_compared}/{reviewable_count or coverage.sections_compared}**"
        f" (degraded/failed: **{coverage.sections_degraded}**)",
        (
            f"- Findings by verdict: Non-compliant **{finding_counts['non_compliant']}** · "
            f"Needs review **{needs_review}** · Compliant **{finding_counts['compliant']}** · "
            f"Insufficient policy context **{ipc_count}**"
        ),
        (
            f"- Critical/important findings (passed rationale/citation guard): "
            f"**{guarded_critical}** critical · **{guarded_important}** important"
        ),
    ]

    caveats: list[str] = []
    if gate["low_routing_sections"]:
        caveats.append(
            f"{len(gate['low_routing_sections'])} section(s) had low routing confidence "
            "and were not conclusively compared"
        )
    if gate["rate_events"] > 0:
        caveats.append(f"{gate['rate_events']} LLM rate-limit event(s) occurred")
    if coverage.is_incomplete:
        caveats.append("; ".join(coverage.incomplete_reasons))
    if ipc_count:
        caveats.append(
            f"{ipc_count} finding(s) are insufficient policy context — "
            "not counted as non-compliance"
        )
    if caveats:
        lines.append(f"- Confidence caveats: {'; '.join(caveats)}")
    else:
        lines.append("- Confidence caveats: none")

    lines.append("")
    lines.append(
        "> Insufficient policy context is **not** a compliance verdict. "
        "It means no comparable policy existed. It is reported separately and "
        "never inflates a non-compliant count."
    )
    lines.append("")

    omitted_ids = list(coverage.omitted_section_ids or [])
    if omitted_ids and reviewable_count > 0:
        omit_map = None
        if artifact is not None:
            cov = dict(artifact.section_coverage or {})
            raw_map = cov.get("section_omit_reasons")
            if isinstance(raw_map, dict):
                omit_map = raw_map
            elif isinstance(artifact.compliance_stats, dict):
                stats_map = artifact.compliance_stats.get("section_omit_reasons")
                if isinstance(stats_map, dict):
                    omit_map = stats_map
        lines.append(_format_sections_without_compare(omitted_ids, omit_map=omit_map))
        lines.append("")

    return lines


def _format_sections_without_compare(
    omitted_ids: list[str],
    *,
    omit_map: dict[str, dict] | None = None,
    cap: int = 12,
) -> str:
    """Counsel/ops line for sections that never entered section compare."""
    from review_agent.services.section_omit_reason import format_omit_reason_summary_line

    if omit_map:
        line = format_omit_reason_summary_line(omit_map, cap=cap)
        if line:
            return line
    ids = [str(sid).strip() for sid in omitted_ids if str(sid).strip()]
    shown = ids[: max(0, cap)]
    parts = ", ".join(f"`{sid}`" for sid in shown)
    extra = len(ids) - len(shown)
    if extra > 0:
        return (
            f"Sections without section compare: {parts}; +{extra} more "
            f"({len(ids)} total)."
        )
    return f"Sections without section compare: {parts} ({len(ids)} total)."


# ── Findings ─────────────────────────────────────────────────────────────────


def _render_findings_section(compare_findings: list[ComplianceFinding]) -> list[str]:
    lines = [
        "## 2. Findings (only real verdicts)",
        "",
    ]
    if not compare_findings:
        lines.append("_No compare findings (non-IPC)._")
        lines.append("")
        return lines

    for finding in compare_findings:
        lines.extend(_finding_block(finding))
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


def _finding_block(finding: ComplianceFinding) -> list[str]:
    section = str(finding.contract_section_id or "").strip() or "—"
    topic = finding_display_title(finding)
    verdict = _verdict_label(finding.status)

    if is_ipc_no_cite(finding):
        grounded = "n/a (insufficient policy — no cite to verify)"
    elif finding.grounded and not is_cite_ungrounded(finding):
        grounded = "yes"
    elif finding.grounded:
        grounded = "yes (cite guard caution)"
    else:
        grounded = "no"

    policy_title = (finding.metadata.get("policy_title") or "").strip()
    lines = [
        f"**[{section}] — {topic} — {verdict}**",
        f"- Severity: {finding.severity.value}",
        f"- Grounded: {grounded}",
        f"- **Silence check:** {_silence_check_line(finding)}",
    ]
    if is_thin_inconclusive(finding):
        hint = thin_evidence_source_hint(finding)
        if hint:
            lines.append(
                f"- Evidence: thin — no policy quote (cite incomplete; source: {hint})."
            )
        else:
            lines.append("- Evidence: thin — no policy quote (cite incomplete; not invented).")
    if policy_title:
        lines.append(f"- Playbook: {policy_title}")
    if finding.policy_document_id:
        lines.append(f"- Policy document: `{finding.policy_document_id}`")

    lines.append("- Contract text:")
    lines.append(f"  > {finding.contract_quote or '—'}")
    if not is_ipc_no_cite(finding):
        lines.append("- Policy text:")
        lines.append(f"  > {finding.policy_quote or '—'}")
    else:
        lines.append("_No contract/policy quotes (IPC — no cite to verify)._")

    lines.append(f"- Rationale: {finding.rationale or '—'}")
    lines.append(f"- Suggested action: {_suggested_action(finding)}")
    lines.append("")
    return lines


# ── IPC ──────────────────────────────────────────────────────────────────────


def _render_ipc_section(
    ipc_findings: list[ComplianceFinding],
    *,
    recommendations: list[str],
) -> list[str]:
    lines = [
        "## 3. Insufficient Policy Context (not a compliance alarm)",
        "",
        "_No matching playbook cite — not a non-compliance verdict. Use this to close policy library gaps._",
        "",
    ]
    if not ipc_findings:
        lines.append("_None._")
        lines.append("")
        return lines

    lines.extend(
        [
            "| Section | Topic | Why no comparison was possible |",
            "|---|---|---|",
        ]
    )
    for finding in ipc_findings:
        section = str(finding.contract_section_id or "").strip() or "—"
        topic = finding_display_title(finding).replace("|", "/")
        reason = ipc_reason_label(finding).replace("|", "/")
        lines.append(f"| `{section}` | {topic} | {reason} |")
    lines.append("")

    if recommendations:
        lines.append(
            "**Recommended policy additions:** "
            + ", ".join(f"**{r}**" for r in recommendations)
        )
    else:
        lines.append(
            "**Recommended policy additions:** None identified from section "
            "categories/titles — add topical policies for IPC clauses."
        )
    lines.append("")

    # Detail cards (optional depth for counsel who expand)
    lines.append("<details>")
    lines.append("<summary>IPC finding detail</summary>")
    lines.append("")
    for finding in ipc_findings:
        lines.extend(_ipc_finding_block(finding))
    lines.append("</details>")
    lines.append("")
    return lines


def _ipc_finding_block(finding: ComplianceFinding) -> list[str]:
    section_id = str(finding.contract_section_id or "").strip() or "—"
    title = finding_display_title(finding)
    reason = ipc_reason_label(finding)
    if is_ipc_no_cite(finding):
        grounded = "n/a (insufficient policy — no cite to verify)"
    elif finding.grounded:
        grounded = "yes"
    else:
        grounded = "no"

    lines = [
        f"### {section_id} — {title} — `INSUFFICIENT_POLICY_CONTEXT`",
        f"- **Reason:** {reason}",
        f"- **Severity:** {finding.severity.value}",
        f"- **Grounded:** {grounded}",
        f"- **Rationale:** {finding.rationale}",
    ]
    if is_ipc_no_cite(finding):
        lines.append("_No contract/policy quotes (IPC — no cite to verify)._")
    else:
        if is_cite_ungrounded(finding):
            contract_label = "Contract quote (ungrounded)"
            policy_label = "Policy quote (ungrounded)"
        else:
            contract_label = "Contract quote"
            policy_label = "Policy quote"
        lines.append(f"- **{contract_label}:** {finding.contract_quote or '—'}")
        lines.append(f"- **{policy_label}:** {finding.policy_quote or '—'}")
    lines.append("")
    return lines


# ── Worth reviewing / obligations ────────────────────────────────────────────


def _render_worth_reviewing_block(artifact: ReviewArtifact) -> list[str]:
    status = artifact.counsel_highlights_status or "empty"
    lines = [
        "## 4. Worth Reviewing (informational, not compliance)",
        "",
        "_Human-judgment flags — vague standards, short notice periods, broad carve-outs. "
        "**Not legal advice** and **not compliance findings**._",
        "",
    ]

    if status == "skipped":
        return []

    if status in ("error", "unavailable"):
        reason = str((artifact.counsel_highlights_stats or {}).get("llm_error") or "").strip()
        reason = reason.split("\n", 1)[0][:120].replace("{", "(").replace("}", ")")
        if reason:
            lines.append(f"_Worth reviewing unavailable for this run ({reason})._")
        else:
            lines.append("_Worth reviewing unavailable for this run._")
        lines.append("")
        return lines

    items = list(artifact.counsel_highlights or [])
    if not items:
        lines.append("_No additional focus areas beyond comparison findings._")
        lines.append("")
        return lines

    for item in items:
        lines.append(f"### {item.topic} — Section {item.section_id} · **{item.severity}**")
        lines.append(f"> {item.contract_quote.strip()}")
        lines.append(f"**Why it matters:** {item.why_it_matters}")
        lines.append(f"**Suggestion:** {item.suggestion}")
        lines.append("")
    return lines


def _render_obligations_block(artifact: ReviewArtifact) -> list[str]:
    """Key contract obligations — informational, below worth-reviewing."""
    from review_agent.config import get_settings

    cfg = get_settings()
    max_chars = cfg.obligations_summary_max_text_chars
    status = artifact.obligations_status or "empty"
    lines = [
        "### Key contract obligations",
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

    for item in items:
        title = item.section_title.strip() or item.section_id
        type_label = f" (`{item.obligation_type}`)" if item.obligation_type else ""
        lines.append(f"#### {item.section_id} — {title}{type_label}")
        quote = item.text.strip()
        if max_chars > 0 and len(quote) > max_chars:
            quote = quote[:max_chars].rstrip() + "…"
        lines.append(f"> {quote}")
        lines.append(f"_Section {item.section_id} · obligation `{item.obligation_id}`_")
        lines.append("")

    if status == "degraded":
        lines.append("_Note: obligation extract reported degraded coverage for this run._")
    if artifact.obligations_truncated:
        shown = len(items)
        lines.append(f"_Showing {shown} obligation(s); additional items omitted from summary._")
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
        # Only flag rows that actually deferred / IPC'd on confidence.
        reason = str(row.evidence_reason or row.evidence_decision or "").lower()
        if reason and "low_routing" not in reason and reason not in {"ipc", "skip", "defer"}:
            # Still include when confidence is clearly low.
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
