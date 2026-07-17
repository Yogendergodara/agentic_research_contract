"""Lawyer-facing obligation summary from pipeline extract (Feature 6)."""

from __future__ import annotations

import re
from typing import Any

from document_core.schemas.compliance import ComplianceFinding
from review_agent.config import ReviewSettings
from review_agent.schemas.review_artifact import ObligationSummaryItem
from review_agent.schemas.obligation import ContractObligation
from review_agent.state.review_state import ReviewState


def _normalize_ws(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip())


def _section_titles(state: ReviewState) -> dict[str, str]:
    titles: dict[str, str] = {}
    for key in ("section_review_sections", "contract_sections"):
        for item in state.get(key) or []:
            if isinstance(item, dict):
                sid = str(item.get("section_id") or "").strip()
                title = str(item.get("title") or "").strip()
            else:
                sid = str(getattr(item, "section_id", "") or "").strip()
                title = str(getattr(item, "title", "") or "").strip()
            if sid and sid not in titles:
                titles[sid] = title
    return titles


def _linked_finding_ids(
    obligation_id: str,
    findings: list[ComplianceFinding],
) -> list[str]:
    linked: list[str] = []
    for finding in findings:
        meta = finding.metadata or {}
        if str(meta.get("obligation_id") or "") == obligation_id:
            linked.append(finding.finding_id)
    return linked


def _extract_skip_reason(stats: dict[str, Any]) -> str:
    if not stats.get("obligation_extract_skipped"):
        return ""
    return str(stats.get("obligation_extract_skip_reason") or "").strip()


def build_obligations_summary(
    state: ReviewState,
    *,
    findings: list[ComplianceFinding] | None = None,
    settings: ReviewSettings,
) -> tuple[list[ObligationSummaryItem], str, bool]:
    """Filter, dedupe, cap obligations for lawyer report. Pure — no I/O."""
    if not settings.obligations_summary_enabled:
        return [], "skipped", False

    extract_stats = dict(state.get("obligation_extract_stats") or {})
    skip_reason = _extract_skip_reason(extract_stats)
    raw_items = state.get("obligations") or []

    if skip_reason and not raw_items:
        return [], "skipped", False

    titles = _section_titles(state)
    final_findings = list(findings or [])
    seen: set[tuple[str, str]] = set()
    summary: list[ObligationSummaryItem] = []

    for raw in raw_items:
        if isinstance(raw, ContractObligation):
            ob = raw
        else:
            try:
                ob = ContractObligation.model_validate(raw)
            except Exception:
                continue
        if ob.is_boilerplate:
            continue
        text = (ob.text or "").strip()
        if not text:
            continue
        dedupe_key = (ob.section_id, _normalize_ws(text).lower())
        if dedupe_key in seen:
            continue
        seen.add(dedupe_key)
        summary.append(
            ObligationSummaryItem(
                obligation_id=ob.obligation_id,
                section_id=ob.section_id,
                section_title=titles.get(ob.section_id, ""),
                obligation_type=ob.obligation_type or "",
                text=text,
                char_start=ob.char_start,
                char_end=ob.char_end,
                extract_source=ob.extract_source,
                linked_finding_ids=_linked_finding_ids(ob.obligation_id, final_findings),
            )
        )

    truncated = False
    max_items = settings.obligations_summary_max_items
    if max_items > 0 and len(summary) > max_items:
        summary = summary[:max_items]
        truncated = True

    batch_failures = int(extract_stats.get("extract_batch_failures") or 0)
    degraded = batch_failures > 0

    if not summary:
        if skip_reason:
            return [], "skipped", truncated
        if degraded:
            return [], "degraded", truncated
        return [], "empty", truncated

    status = "degraded" if degraded else "ok"
    return summary, status, truncated
