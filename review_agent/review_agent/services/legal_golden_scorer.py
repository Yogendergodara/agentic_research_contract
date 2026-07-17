"""Phase 6 structural gates for legal golden eval (G-01..G-11)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from review_agent.services.grounding_metrics import is_cite_verified

INCONCLUSIVE_STATUSES = frozenset({"INCONCLUSIVE", "INSUFFICIENT_POLICY_CONTEXT"})


@dataclass
class GateResult:
    gate_id: str
    passed: bool
    detail: str = ""


@dataclass
class StructuralScore:
    item_id: str
    lane: str
    evaluable: bool
    gates: list[GateResult] = field(default_factory=list)
    unevaluable_reasons: list[str] = field(default_factory=list)

    @property
    def structural_pass(self) -> bool:
        return self.evaluable and all(g.passed for g in self.gates)

    def to_dict(self) -> dict[str, Any]:
        return {
            "item_id": self.item_id,
            "lane": self.lane,
            "evaluable": self.evaluable,
            "structural_pass": self.structural_pass,
            "gates": [{"id": g.gate_id, "passed": g.passed, "detail": g.detail} for g in self.gates],
            "unevaluable_reasons": self.unevaluable_reasons,
        }


def _norm(s: Any) -> str:
    return str(s or "").strip()


def _coerce_dict(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    return {}


def _normalize_findings(raw: list[Any] | None) -> list[dict[str, Any]]:
    if not raw:
        return []
    out: list[dict[str, Any]] = []
    for item in raw:
        if isinstance(item, dict):
            out.append(item)
        elif hasattr(item, "model_dump"):
            out.append(item.model_dump(mode="json"))
        else:
            out.append({"dimension_label": str(item)})
    return out


def _findings_list(artifacts: dict[str, Any], findings: list[Any] | None) -> list[dict[str, Any]]:
    if findings:
        return _normalize_findings(findings)
    report = artifacts.get("report") or {}
    report_dict = _coerce_dict(report)
    raw = report_dict.get("findings") or []
    return _normalize_findings(raw if isinstance(raw, list) else [])


def _findings_counts(artifacts: dict[str, Any]) -> dict[str, Any]:
    counts = artifacts.get("findings_counts") or {}
    return counts if isinstance(counts, dict) else {}


def _count_findings(findings: list[dict[str, Any]], counts: dict[str, Any]) -> int:
    if counts.get("total") is not None:
        return int(counts["total"])
    return len(findings)


def _quote_in_text(quote: str, text: str) -> bool:
    """Match production grounding normalize — not raw ``in`` (newline/space variance)."""
    q = _norm(quote)
    if not q:
        return True
    if not (text or "").strip():
        return False
    from document_core.services.quote_match import quote_matches

    return quote_matches(q, text)


_INFORMATIONAL_GAP_TYPES = frozenset(
    {"no_policy", "coverage_backfill", "playbook_gap", "compare_omitted"}
)


def build_findings_diag(
    review: dict[str, Any],
    *,
    contract_text: str,
    item_id: str = "",
    ingest_contract_text: str | None = None,
) -> dict[str, Any]:
    """Wave 4 B0 — export finding fields needed to classify G-04/G-05 (B1/B2/B3)."""
    artifacts = _artifacts_from_direct_review(review)
    findings, findings_source = _resolve_findings_from_direct_review(review, artifacts)
    pre_findings = _pre_grounding_findings(review)
    scored_grounded = _grounded_true_count(findings)
    pre_grounded = _grounded_true_count(pre_findings)
    divergence_warn = bool(pre_findings) and pre_grounded != scored_grounded
    ingest_text = _norm(ingest_contract_text) if ingest_contract_text is not None else ""
    if not ingest_text:
        # Prefer engine-ingested contract text when present on the review dict.
        ingest_text = _norm(review.get("contract_text"))
    rows: list[dict[str, Any]] = []
    for finding in findings:
        meta = finding.get("metadata") if isinstance(finding.get("metadata"), dict) else {}
        quote = _norm(finding.get("contract_quote"))
        status = _norm(finding.get("status")).upper()
        gap_type = _norm(meta.get("gap_type"))
        grounded = bool(finding.get("grounded", False))
        quote_in_fixture = _quote_in_text(quote, contract_text) if quote else True
        quote_in_ingest = _quote_in_text(quote, ingest_text) if quote and ingest_text else None
        g04_fail = bool(quote) and not quote_in_fixture
        g05_fail = status not in INCONCLUSIVE_STATUSES and not grounded
        bucket = classify_grounding_bucket(
            status=status,
            grounded=grounded,
            gap_type=gap_type,
            quote_in_fixture=quote_in_fixture,
            quote_in_ingest=quote_in_ingest,
            has_quote=bool(quote),
        )
        rows.append(
            {
                "dimension_label": _norm(finding.get("dimension_label")),
                "status": status,
                "grounded": grounded,
                "gap_type": gap_type or None,
                "contract_quote": quote[:240],
                "quote_len": len(quote),
                "quote_in_fixture": quote_in_fixture,
                "quote_in_ingest": quote_in_ingest,
                "g04_fail": g04_fail,
                "g05_fail": g05_fail,
                "bucket": bucket,
                "grounding_failed": bool(meta.get("grounding_failed")),
                "prior_status": meta.get("prior_status"),
                "metadata_keys": sorted(meta.keys()),
            }
        )
    bucket_counts: dict[str, int] = {}
    for row in rows:
        if row["g04_fail"] or row["g05_fail"]:
            bucket_counts[row["bucket"]] = bucket_counts.get(row["bucket"], 0) + 1
    return {
        "item_id": item_id,
        "findings_source": findings_source,
        "findings_total": len(rows),
        "grounded_true_count": scored_grounded,
        "pre_grounding_total": len(pre_findings),
        "pre_grounding_grounded_true_count": pre_grounded,
        "divergence_warn": divergence_warn,
        "g04_fail_count": sum(1 for r in rows if r["g04_fail"]),
        "g05_fail_count": sum(1 for r in rows if r["g05_fail"]),
        "bucket_counts_on_fails": bucket_counts,
        "incomplete": review.get("incomplete"),
        "response_usable": review.get("response_usable"),
        "findings": rows,
    }


def classify_grounding_bucket(
    *,
    status: str,
    grounded: bool,
    gap_type: str,
    quote_in_fixture: bool,
    quote_in_ingest: bool | None,
    has_quote: bool,
) -> str:
    """Classify one finding into Wave 4 triage buckets B1/B2/B3/ok."""
    status_u = _norm(status).upper()
    g05_fail = status_u not in INCONCLUSIVE_STATUSES and not grounded
    g04_fail = bool(has_quote) and not quote_in_fixture

    if gap_type in _INFORMATIONAL_GAP_TYPES and g05_fail:
        return "B3"
    if not g04_fail and not g05_fail:
        return "ok"
    if g04_fail and quote_in_ingest is True:
        return "B1"
    if g04_fail and quote_in_ingest is False:
        return "B2"
    if g04_fail:
        return "B1_or_B2"
    return "B2"


def _gate_f5_f6_failed(artifacts: dict[str, Any]) -> tuple[bool, bool]:
    ch = artifacts.get("counsel_highlights")
    ch_status = _norm(artifacts.get("counsel_highlights_status"))
    if ch_status == "error":
        highlights_error = True
    elif isinstance(ch, dict):
        highlights_error = _norm(ch.get("status")) == "error"
    else:
        highlights_error = False

    obs = artifacts.get("obligations_summary")
    obligations_degraded = False
    obs_status = _norm(artifacts.get("obligations_status"))
    if obs_status in ("degraded", "error"):
        obligations_degraded = True
    elif isinstance(obs, dict):
        obligations_degraded = bool(obs.get("degraded"))
    elif isinstance(obs, list) and artifacts.get("obligations_summary_degraded"):
        obligations_degraded = True
    return highlights_error, obligations_degraded


def score_platform_response(
    item: dict[str, Any],
    *,
    response_usable: bool | None,
    incomplete: bool | None,
    error_code: str | None,
    success: bool,
    output_md: str,
    artifacts: dict[str, Any],
    contract_text: str,
    elapsed_s: float,
    timeout_seconds: float = 600.0,
) -> StructuralScore:
    """Score AgentResponse-shaped platform result."""
    return _score_common(
        item,
        response_usable=response_usable,
        incomplete=incomplete,
        error_code=error_code,
        output_md=output_md,
        artifacts=artifacts,
        contract_text=contract_text,
        findings=None,
        elapsed_s=elapsed_s,
        timeout_seconds=timeout_seconds,
        scoped=artifacts.get("scoped_check") if isinstance(artifacts.get("scoped_check"), dict) else None,
        contract_qa=artifacts.get("contract_qa") if isinstance(artifacts.get("contract_qa"), dict) else None,
    )


def _artifacts_from_direct_review(review: dict[str, Any]) -> dict[str, Any]:
    """Flatten run_review state / report into scorer artifact shape."""
    artifacts: dict[str, Any] = {}
    raw_art = review.get("artifact")
    if raw_art is not None:
        artifacts.update(_coerce_dict(raw_art))
    report = review.get("report")
    if report is not None:
        report_dict = _coerce_dict(report)
        artifacts["report"] = report_dict
        meta_art = (report_dict.get("metadata") or {}).get("artifact")
        if isinstance(meta_art, dict):
            for key, value in meta_art.items():
                artifacts.setdefault(key, value)
    for key in (
        "counsel_highlights_status",
        "counsel_highlights",
        "obligations_status",
        "obligations_summary",
        "findings_counts",
    ):
        if key in review:
            val = review[key]
            artifacts[key] = _coerce_dict(val) if key.endswith("_summary") and not isinstance(val, list) else (
                [_coerce_dict(x) if hasattr(x, "model_dump") else x for x in val]
                if isinstance(val, list)
                else val
            )
    return artifacts


def _output_markdown_from_review(review: dict[str, Any], artifacts: dict[str, Any]) -> str:
    for source in (review, artifacts):
        if isinstance(source, dict):
            md = _norm(source.get("summary_markdown") or source.get("output"))
            if md:
                return md
    report = review.get("report")
    if report is not None:
        if hasattr(report, "summary_markdown"):
            return _norm(report.summary_markdown)
        report_dict = _coerce_dict(report)
        return _norm(report_dict.get("summary_markdown") or report_dict.get("markdown"))
    return ""


def _grounded_true_count(findings: list[dict[str, Any]]) -> int:
    """Count cite-verified findings only (excludes IPC-no-cite / gap no-cite)."""
    return sum(1 for f in findings if is_cite_verified(f))


def _resolve_findings_from_direct_review(
    review: dict[str, Any],
    artifacts: dict[str, Any],
) -> tuple[list[dict[str, Any]], str]:
    """Prefer post-grounding findings; return ``(findings, findings_source)``.

    ``run_review`` returns full graph state: ``findings`` are pre-grounding
    (default ``grounded=False``), while ``grounded_findings`` / ``report.findings``
    are post-grounding. Scoring the former falsely fails G-04/G-05.
    """
    report = review.get("report")
    if report is not None:
        if hasattr(report, "findings"):
            normalized = _normalize_findings(report.findings)
            if normalized:
                return normalized, "report"
        report_dict = _coerce_dict(report)
        normalized = _normalize_findings(report_dict.get("findings"))
        if normalized:
            return normalized, "report"

    grounded = review.get("grounded_findings")
    if isinstance(grounded, list) and grounded:
        return _normalize_findings(grounded), "grounded_findings"

    raw = review.get("findings")
    if isinstance(raw, list) and raw:
        return _normalize_findings(raw), "findings"

    fallback = _findings_list(artifacts, None)
    return fallback, "artifacts" if fallback else "none"


def _findings_from_direct_review(review: dict[str, Any], artifacts: dict[str, Any]) -> list[dict[str, Any]]:
    findings, _source = _resolve_findings_from_direct_review(review, artifacts)
    return findings


def _pre_grounding_findings(review: dict[str, Any]) -> list[dict[str, Any]]:
    raw = review.get("findings")
    if isinstance(raw, list) and raw:
        return _normalize_findings(raw)
    return []



def _incomplete_from_direct_review(
    review: dict[str, Any],
    artifacts: dict[str, Any],
    output_md: str,
) -> bool:
    """Single source of truth for G-02 — aligns with product trust fields."""
    if review.get("incomplete") is True:
        return True
    if artifacts.get("incomplete") is True:
        return True
    reasons = artifacts.get("incomplete_reasons")
    if isinstance(reasons, list) and reasons:
        return True
    stats = review.get("compliance_stats") or {}
    if isinstance(stats, dict) and stats.get("review_timeout") is True:
        return True
    return "**REVIEW INCOMPLETE:**" in output_md


def _response_usable_from_direct_review(review: dict[str, Any], *, incomplete: bool) -> bool:
    """G-01 must not pass when G-02 incomplete (production-safe alignment)."""
    if incomplete:
        return False
    raw = review.get("response_usable")
    if raw is not None:
        return bool(raw)
    return True


def score_direct_review(
    item: dict[str, Any],
    review: dict[str, Any],
    *,
    contract_text: str,
    elapsed_s: float | None = None,
    timeout_seconds: float = 600.0,
) -> StructuralScore:
    """Score run_review / direct MCP review dict."""
    artifacts = _artifacts_from_direct_review(review)
    output_md = _output_markdown_from_review(review, artifacts)
    findings = _findings_from_direct_review(review, artifacts)
    incomplete = _incomplete_from_direct_review(review, artifacts, output_md)
    response_usable = _response_usable_from_direct_review(review, incomplete=incomplete)
    return _score_common(
        item,
        response_usable=response_usable,
        incomplete=incomplete,
        error_code=review.get("error_code") or artifacts.get("error_code"),
        output_md=output_md,
        artifacts=artifacts,
        contract_text=contract_text,
        findings=findings,
        elapsed_s=float(elapsed_s if elapsed_s is not None else review.get("elapsed_seconds") or 0),
        timeout_seconds=timeout_seconds,
    )


def _score_common(
    item: dict[str, Any],
    *,
    response_usable: bool | None,
    incomplete: bool | None,
    error_code: str | None,
    output_md: str,
    artifacts: dict[str, Any],
    contract_text: str,
    findings: list[dict[str, Any]] | None,
    elapsed_s: float,
    timeout_seconds: float,
    scoped: dict[str, Any] | None = None,
    contract_qa: dict[str, Any] | None = None,
) -> StructuralScore:
    item_id = _norm(item.get("item_id"))
    lane = _norm(item.get("lane"))
    gates_spec = item.get("structural_gates") or {}
    acceptable_soft_fail = bool(gates_spec.get("acceptable_soft_fail"))

    score = StructuralScore(item_id=item_id, lane=lane, evaluable=True)
    findings_list = _findings_list(artifacts, findings)
    counts = _findings_counts(artifacts)

    # G-01
    if gates_spec.get("require_response_usable", True):
        ok = response_usable is True
        score.gates.append(GateResult("G-01", ok, f"response_usable={response_usable!r}"))
        if not ok:
            score.evaluable = False
            score.unevaluable_reasons.append("response_usable not true")

    # G-02
    if incomplete is True:
        score.gates.append(GateResult("G-02", False, "incomplete=true"))
        score.evaluable = False
        score.unevaluable_reasons.append("incomplete run")
    else:
        score.gates.append(GateResult("G-02", True))

    # G-03
    code = _norm(error_code)
    if code:
        score.gates.append(GateResult("G-03", False, f"error_code={code}"))
        score.evaluable = False
        score.unevaluable_reasons.append(f"error_code={code}")
    else:
        score.gates.append(GateResult("G-03", True))

    if not score.evaluable:
        return score

    # G-04 Case 1 / findings quotes
    if lane == "contract_qa" and contract_qa:
        quote = _norm(contract_qa.get("contract_quote"))
        ok = _quote_in_text(quote, contract_text) if quote else bool(contract_qa.get("found"))
        score.gates.append(GateResult("G-04", ok, "contract_qa quote grounding"))
    elif lane in ("policy_compare", "adhoc_test", "scoped_check"):
        bad_quotes = []
        for f in findings_list:
            cq = _norm(f.get("contract_quote"))
            if cq and not _quote_in_text(cq, contract_text):
                bad_quotes.append(cq[:40])
        if scoped:
            sq = _norm(scoped.get("contract_quote"))
            if sq and not _quote_in_text(sq, contract_text):
                bad_quotes.append(sq[:40])
        ok = not bad_quotes
        score.gates.append(
            GateResult("G-04", ok, "ok" if ok else f"ungrounded quotes: {bad_quotes[:3]}")
        )

    # G-05 grounded flag (IPC already excluded via INCONCLUSIVE_STATUSES)
    if gates_spec.get("require_grounded_quotes", True) and findings_list:
        bad = []
        for f in findings_list:
            status = _norm(f.get("status")).upper()
            if status in INCONCLUSIVE_STATUSES:
                continue
            if not f.get("grounded", False):
                bad.append(_norm(f.get("dimension_label")) or "finding")
        ok = not bad
        score.gates.append(
            GateResult("G-05", ok, "ok" if ok else f"ungrounded findings: {bad[:5]}")
        )

    # G-06 counts
    total = _count_findings(findings_list, counts)
    report_n = len(findings_list)
    if counts.get("total") is not None and report_n and int(counts["total"]) != report_n:
        score.gates.append(
            GateResult("G-06", False, f"counts.total={counts['total']} report={report_n}")
        )
    else:
        score.gates.append(GateResult("G-06", True, f"total={total}"))

    min_findings = int(gates_spec.get("min_findings") or 0)
    if min_findings and lane in ("policy_compare", "adhoc_test") and total < min_findings:
        score.gates.append(
            GateResult("G-06b", False, f"min_findings={min_findings} actual={total}")
        )

    # G-07 disclaimer
    if lane in ("policy_compare", "adhoc_test"):
        ok = "Assistive review only" in output_md
        score.gates.append(GateResult("G-07", ok, "disclaimer footer"))

    # G-08 compare_failed on labeled dimensions (finding metadata only — DA-7)
    labeled_dims = []
    label = item.get("signed_off_label") or item.get("candidate_expectations") or {}
    for gap in label.get("expected_gaps") or []:
        if _norm(gap.get("expected_status")).upper() == "COMPLIANT":
            labeled_dims.append(_norm(gap.get("dimension_label")).lower())
    if labeled_dims and findings_list:
        failed = []
        for f in findings_list:
            dim = _norm(f.get("dimension_label")).lower()
            meta = f.get("metadata") or {}
            if dim in labeled_dims and _norm(meta.get("gap_type")) == "compare_failed":
                failed.append(dim)
        ok = not failed
        score.gates.append(
            GateResult("G-08", ok, "ok" if ok else f"compare_failed on: {failed}")
        )

    # G-09 scope_note
    if lane == "scoped_check":
        ok = bool(scoped and _norm(scoped.get("scope_note")))
        score.gates.append(GateResult("G-09", ok, "scope_note present"))

    # G-10 timeout
    ok = elapsed_s < timeout_seconds
    score.gates.append(
        GateResult("G-10", ok, f"elapsed={elapsed_s:.1f}s limit={timeout_seconds}")
    )

    # G-11 soft fail
    if lane in ("policy_compare", "adhoc_test"):
        hi_err, ob_deg = _gate_f5_f6_failed(artifacts)
        both_bad = hi_err and ob_deg
        ok = acceptable_soft_fail or not both_bad
        score.gates.append(
            GateResult("G-11", ok, f"highlights_error={hi_err} obligations_degraded={ob_deg}")
        )

    return score


def build_structural_scorecard(results: list[StructuralScore]) -> dict[str, Any]:
    by_lane: dict[str, list[StructuralScore]] = {}
    for r in results:
        by_lane.setdefault(r.lane, []).append(r)
    lane_summary = {}
    for lane, rows in by_lane.items():
        evaluable = [r for r in rows if r.evaluable]
        passed = [r for r in evaluable if r.structural_pass]
        lane_summary[lane] = {
            "total": len(rows),
            "evaluable": len(evaluable),
            "structural_pass": len(passed),
            "pass_rate": round(len(passed) / len(evaluable), 3) if evaluable else 0.0,
        }
    all_evaluable = [r for r in results if r.evaluable]
    all_pass = [r for r in all_evaluable if r.structural_pass]

    c2_all = [r for r in results if r.lane == "policy_compare"]
    c2_non_xec = [r for r in c2_all if "xecurify" not in (r.item_id or "").lower()]
    c2_xec = [r for r in c2_all if "xecurify" in (r.item_id or "").lower()]

    def _rate(rows: list[StructuralScore]) -> dict[str, Any]:
        evaluable = [r for r in rows if r.evaluable]
        passed = [r for r in evaluable if r.structural_pass]
        return {
            "total": len(rows),
            "evaluable": len(evaluable),
            "structural_pass": len(passed),
            "pass_rate": round(len(passed) / len(evaluable), 3) if evaluable else 0.0,
            "acme_or_wmd_pass": any(
                r.structural_pass and r.evaluable and (
                    "acme" in (r.item_id or "").lower() or "wmd" in (r.item_id or "").lower()
                )
                for r in rows
            ),
        }

    return {
        "items": len(results),
        "evaluable": len(all_evaluable),
        "structural_pass": len(all_pass),
        "structural_pass_rate": round(len(all_pass) / len(all_evaluable), 3) if all_evaluable else 0.0,
        "by_lane": lane_summary,
        "c2_all": _rate(c2_all),
        "c2_non_xec": _rate(c2_non_xec),
        "c2_xecurify_informational": _rate(c2_xec),
        "results": [r.to_dict() for r in results],
    }
