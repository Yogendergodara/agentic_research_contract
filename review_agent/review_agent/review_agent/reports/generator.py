"""Markdown report generation."""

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


def render_markdown_report(
    report: ReviewReport,
    *,
    artifact: ReviewArtifact | None = None,
    llm_summary_paragraph: str = "",
) -> str:
    lines = [
        f"# Compliance Review — {report.contract_title}",
        "",
        f"**Tenant:** {report.tenant_id}  ",
        f"**Contract document:** `{report.contract_document_id}`  ",
        f"**Structure confidence:** {report.structure_confidence}",
        "",
    ]

    # Render-time partition only — report.findings unchanged (includes IPC).
    compare_findings, ipc_findings = partition_findings_for_report(
        list(report.findings or [])
    )

    summary_lines = _render_executive_summary(
        report,
        artifact,
        ipc_count=len(ipc_findings),
    )
    if summary_lines:
        lines.extend(summary_lines)
        if llm_summary_paragraph:
            lines.append("")
            lines.append(llm_summary_paragraph)
        lines.append("")

    counsel_warnings, operator_notes = split_counsel_and_ops_warnings(
        list(report.warnings or [])
    )
    if counsel_warnings:
        lines.append("## Warnings")
        for warning in counsel_warnings:
            lines.append(f"- {warning}")
        lines.append("")

    lines.append("## Findings")
    if not compare_findings:
        if ipc_findings:
            lines.append("_No compare findings (non-IPC)._")
        else:
            lines.append("_No findings produced._")
    else:
        for finding in compare_findings:
            lines.extend(_finding_block(finding))

    if ipc_findings:
        lines.append("")
        lines.append(f"## Insufficient policy context ({len(ipc_findings)})")
        lines.append("_No matching playbook cite — not a non-compliance verdict._")
        lines.append("")
        for finding in ipc_findings:
            lines.extend(_ipc_finding_block(finding))

    if artifact is not None:
        lines.append("")
        lines.extend(_render_obligations_block(artifact))
        lines.extend(_render_worth_seeing_block(artifact))
        lines.append("")
        if operator_notes:
            lines.append("## Appendix: Operator notes")
            for note in operator_notes:
                lines.append(f"- {note}")
            lines.append("")
        lines.extend(_render_ops_block(artifact))
    elif operator_notes:
        lines.append("")
        lines.append("## Appendix: Operator notes")
        for note in operator_notes:
            lines.append(f"- {note}")
        lines.append("")

    append_report_footer(lines)
    return "\n".join(lines)


def _format_sections_without_compare(
    omitted_ids: list[str],
    *,
    omit_map: dict[str, dict] | None = None,
    cap: int = 12,
) -> str:
    """Counsel/ops line for sections that never entered section compare (Phase D + A0b)."""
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


def _render_executive_summary(
    report: ReviewReport,
    artifact: ReviewArtifact | None,
    *,
    ipc_count: int | None = None,
) -> list[str]:
    coverage = summarize_review_coverage(report=report, artifact=artifact)
    ops = artifact.ops if artifact else None
    reviewable_count = coverage.sections_reviewable
    discovery_count = coverage.policies_discovered
    if not reviewable_count and artifact:
        reviewable_count = len(artifact.sections)
    elif not reviewable_count and report.metadata:
        reviewable_count = int(report.metadata.get("reviewable_section_count") or 0)
    if not discovery_count and artifact:
        discovery_count = len(
            (artifact.discovery or {}).get("discovered_policy_document_ids") or []
        )
    elif not discovery_count and report.metadata:
        discovery_count = len(report.metadata.get("discovered_policy_document_ids") or [])

    finding_counts = compute_findings_counts(report.findings)
    non_compliant = finding_counts["non_compliant"]
    critical = finding_counts["critical"]
    policy_conflict = (
        ops.policy_conflict_count
        if ops
        else finding_counts["policy_conflict"]
    )
    retrieval_retry = ops.retrieval_retry_sections if ops else 0
    backfill = ops.backfill_count if ops else int(
        (report.metadata.get("section_coverage") or {}).get("backfill_count") or 0
    )
    ungrounded = ops.ungrounded_count if ops else sum(
        1 for f in report.findings if is_cite_ungrounded(f)
    )
    guard_failed = ops.guard_failed if ops else 0
    guard_inference = ops.guard_inference_ok if ops else 0
    quote_repaired = ops.quote_repair_success if ops else 0
    downgrade_validate = 0
    obligation_covered = 0
    obligation_expected = 0
    if artifact and artifact.compliance_stats:
        rc = artifact.compliance_stats.get("review_confidence") or {}
        downgrade_validate = int(rc.get("downgrade_quote_validate") or 0)
        stats = artifact.compliance_stats
        obligation_expected = int(stats.get("extract_sections_expected") or 0)
        obligation_covered = int(stats.get("extract_sections_covered") or 0)
    elif report.metadata:
        rc = report.metadata.get("review_confidence") or {}
        downgrade_validate = int(rc.get("downgrade_quote_validate") or 0)

    if ipc_count is None:
        ipc_count = sum(
            1
            for finding in report.findings
            if finding.status == ComplianceStatus.INSUFFICIENT_POLICY_CONTEXT
        )

    if reviewable_count > 0:
        compare_coverage_line = (
            f"Section compare coverage: **{coverage.sections_compared}/{reviewable_count}** "
            f"compared, **{coverage.sections_degraded}** degraded/failed."
        )
    else:
        compare_coverage_line = (
            f"Section compare coverage: **{coverage.sections_compared}** compared, "
            f"**{coverage.sections_degraded}** degraded/failed."
        )

    lines = [
        "## Executive summary",
        "",
        f"Reviewed **{reviewable_count}** contract sections against **{discovery_count}** discovered policies. "
        f"**{non_compliant}** non-compliant, **{critical}** critical, **{policy_conflict}** policy conflicts.",
        compare_coverage_line,
    ]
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
        lines.append(
            _format_sections_without_compare(omitted_ids, omit_map=omit_map)
        )
    if coverage.rate_limit_events > 0:
        lines.append(f"LLM rate-limit events during review: **{coverage.rate_limit_events}**.")
    if coverage.obligation_extract_pct is not None:
        lines.append(
            f"Obligation extract coverage: **{coverage.obligation_extract_pct}%** "
            f"of sections ({obligation_covered}/{obligation_expected})."
        )
    if coverage.is_incomplete:
        reasons = "; ".join(coverage.incomplete_reasons)
        lines.append(f"**REVIEW INCOMPLETE:** {reasons} — do not treat as full contract sign-off.")
    if ipc_count >= 1:
        lines.append(
            f"Insufficient policy context: **{ipc_count}** finding(s) — "
            "see section below (not non-compliance)."
        )
    if coverage.policy_recommendations:
        lines.append(
            "Recommended policy library additions: "
            + ", ".join(f"**{r}**" for r in coverage.policy_recommendations)
            + "."
        )
    elif ipc_count >= 1:
        lines.append(
            "Recommended policy library additions: **None identified** from "
            "section categories/titles — add topical policies for IPC clauses."
        )
    lines.append(
        f"Retrieval retried **{retrieval_retry}** section(s); **{backfill}** coverage backfill(s). "
        f"**{downgrade_validate}** finding(s) downgraded at compare quote validate; "
        f"**{ungrounded}** failed MCP quote grounding; **{guard_failed}** failed rationale guard; "
        f"**{guard_inference}** inference-only (OK); **{quote_repaired}** quote(s) repaired."
    )
    return lines


def _render_obligations_block(artifact: ReviewArtifact) -> list[str]:
    """Feature 6 — key contract obligations below findings."""
    from review_agent.config import get_settings

    cfg = get_settings()
    max_chars = cfg.obligations_summary_max_text_chars
    status = artifact.obligations_status or "empty"
    lines = [
        "## Key contract obligations",
        "_Important duties and restrictions from the contract (not policy comparison)._",
        "",
    ]

    if status == "skipped":
        lines.append("_Obligations summary not available for this run._")
        return lines

    items = list(artifact.obligations_summary or [])
    if not items:
        if status == "degraded":
            lines.append("_No substantive obligations extracted (extract degraded)._")
        else:
            lines.append("_No substantive obligations extracted._")
        return lines

    for item in items:
        title = item.section_title.strip() or item.section_id
        type_label = f" (`{item.obligation_type}`)" if item.obligation_type else ""
        lines.append(f"### {item.section_id} — {title}{type_label}")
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
    return lines


def _render_worth_seeing_block(artifact: ReviewArtifact) -> list[str]:
    """Feature 5 — counsel highlights below obligations."""
    status = artifact.counsel_highlights_status or "empty"
    if status == "skipped":
        return []

    lines = [
        "## Worth seeing",
        "_Important lines and suggested focus areas — not legal advice._",
        "",
    ]

    if status in ("error", "unavailable"):
        reason = str((artifact.counsel_highlights_stats or {}).get("llm_error") or "").strip()
        reason = reason.split("\n", 1)[0][:120]
        if reason:
            lines.append(f"_Worth seeing unavailable for this run ({reason})._")
        else:
            lines.append("_Worth seeing unavailable for this run._")
        return lines

    items = list(artifact.counsel_highlights or [])
    if not items:
        lines.append("_No additional focus areas beyond comparison findings._")
        return lines

    for item in items:
        lines.append(f"### {item.topic} — Section {item.section_id} · **{item.severity}**")
        lines.append(f"> {item.contract_quote.strip()}")
        lines.append(f"**Why it matters:** {item.why_it_matters}")
        lines.append(f"**Suggestion:** {item.suggestion}")
        lines.append("")

    return lines


def _render_ops_block(artifact: ReviewArtifact) -> list[str]:
    ops = artifact.ops
    return [
        "## Appendix: Pipeline operations",
        "",
        "| Metric | Value |",
        "|--------|------:|",
        f"| Retrieval retries (sections) | {ops.retrieval_retry_sections} |",
        f"| Max retrieval attempts used | {ops.retrieval_max_attempts_used} |",
        f"| Zero-hit sections | {ops.retrieval_zero_hit_sections} |",
        f"| Degraded sections | {ops.degraded_section_count} |",
        f"| Zero-hit section IDs | {', '.join(ops.retrieval_zero_hit_section_ids) or '—'} |",
        f"| Compare LLM batches failed | {ops.llm_batches_failed} |",
        f"| Gap LLM sections | {ops.gap_llm_sections} |",
        f"| Superseded findings | {ops.superseded_count} |",
        f"| Ungrounded findings | {ops.ungrounded_count} |",
        f"| Grounding downgrades | {ops.grounding_downgraded_count} |",
        f"| Coverage backfill | {ops.backfill_count} |",
        f"| Post-grounding backfill | {ops.post_grounding_backfill_count} |",
        f"| Playbook compare findings | {ops.playbook_compare_count} |",
        f"| Policy conflicts | {ops.policy_conflict_count} |",
        f"| Rationale guard checked | {ops.guard_checked} |",
        f"| Rationale guard failed | {ops.guard_failed} |",
        f"| Quote repair attempts | {ops.quote_repair_attempts} |",
        f"| Quote repair success | {ops.quote_repair_success} |",
        f"| Guard inference OK | {ops.guard_inference_ok} |",
        f"| Guard rationale repair attempts | {ops.guard_repair_attempts} |",
        f"| Guard rationale repair success | {ops.guard_repair_success} |",
    ]


def _finding_block(finding: ComplianceFinding) -> list[str]:
    """Compare findings card. Still handles IPC for test_r6 grounded n/a honesty."""
    if is_ipc_no_cite(finding):
        grounded = "n/a (insufficient policy — no cite to verify)"
    elif finding.grounded:
        grounded = "yes"
    else:
        grounded = "no"
    policy_title = (finding.metadata.get("policy_title") or "").strip()
    lines = [
        f"### {finding.dimension_label} — `{finding.status.value}`",
        f"- **Severity:** {finding.severity.value}",
        f"- **Grounded:** {grounded}",
    ]
    if is_thin_inconclusive(finding):
        hint = thin_evidence_source_hint(finding)
        if hint:
            lines.append(
                f"- **Evidence:** thin — no policy quote (cite incomplete; not invented; "
                f"source: {hint})."
            )
        else:
            lines.append(
                "- **Evidence:** thin — no policy quote (cite incomplete; not invented)."
            )
    if policy_title:
        lines.append(f"- **Playbook:** {policy_title}")
    if finding.policy_document_id:
        lines.append(f"- **Policy document:** `{finding.policy_document_id}`")
    if finding.status.value == "NON_COMPLIANT" and policy_title:
        lines.append(f"- **Violated policy:** {policy_title} — {finding.dimension_label}")
    lines.append(f"- **Rationale:** {finding.rationale}")
    # R6: IPC-no-cite must not use "(ungrounded)" quote labels even if grounded=False.
    if is_cite_ungrounded(finding):
        contract_label = "Contract quote (ungrounded)"
        policy_label = "Policy quote (ungrounded)"
        nc_contract = "Contract text (ungrounded; violates policy)"
        nc_policy = "Policy text (ungrounded; required standard)"
    else:
        contract_label = "Contract quote"
        policy_label = "Policy quote"
        nc_contract = "Contract text (violates policy)"
        nc_policy = "Policy text (required standard)"
    if finding.status == ComplianceStatus.NON_COMPLIANT:
        lines.append(f"- **{nc_contract}:**")
        lines.append(f"  > {finding.contract_quote or '—'}")
        lines.append(f"- **{nc_policy}:**")
        lines.append(f"  > {finding.policy_quote or '—'}")
    elif is_ipc_no_cite(finding):
        lines.append("_No contract/policy quotes (IPC — no cite to verify)._")
    else:
        lines.extend(
            [
                f"- **{contract_label}:** {finding.contract_quote or '—'}",
                f"- **{policy_label}:** {finding.policy_quote or '—'}",
            ]
        )
    lines.append("")
    return lines


def _ipc_finding_block(finding: ComplianceFinding) -> list[str]:
    """IPC section card — reason label + B1 title; reuses grounded/quote honesty."""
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
        f"### {section_id} — {title} — `{finding.status.value}`",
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
