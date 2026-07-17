"""Dump Phase7 IPC reason histogram (W5b + W5b-2 Slice-0 decision)."""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path
from typing import Any

# Defaults aligned with ReviewSettings — dump must not recompute topic gate.
_EVIDENCE_MIN_SCORE = 0.35
_MIN_B_FOR_DECISION = 6


def _findings_from_payload(data: dict[str, Any]) -> list[dict[str, Any]]:
    findings = data.get("findings")
    if isinstance(findings, list):
        return [f for f in findings if isinstance(f, dict)]
    report = data.get("report") or {}
    findings = report.get("findings")
    if isinstance(findings, list):
        return [f for f in findings if isinstance(f, dict)]
    artifact = data.get("artifact")
    if isinstance(artifact, str):
        try:
            artifact = json.loads(artifact)
        except json.JSONDecodeError:
            artifact = None
    if isinstance(artifact, dict):
        findings = artifact.get("findings")
        if isinstance(findings, list):
            return [f for f in findings if isinstance(f, dict)]
    return []


def _case_id_from_path(path: Path) -> str:
    stem = path.stem
    for suffix in ("_pcov_smoke", "_vra_smoke"):
        if stem.endswith(suffix):
            return stem[: -len(suffix)]
    return stem


def _routing_audit(meta: dict[str, Any]) -> dict[str, Any]:
    audit = meta.get("routing_audit")
    return audit if isinstance(audit, dict) else {}


def _evidence_reason(meta: dict[str, Any]) -> str:
    audit = _routing_audit(meta)
    if audit:
        evidence = audit.get("evidence")
        if isinstance(evidence, dict):
            nested = str(evidence.get("reason") or "").strip()
            if nested:
                return nested
        return str(audit.get("evidence_reason") or "").strip()
    return str(meta.get("evidence_reason") or "").strip()


def _evidence_decision(meta: dict[str, Any]) -> str:
    audit = _routing_audit(meta)
    if audit:
        evidence = audit.get("evidence")
        if isinstance(evidence, dict):
            nested = str(evidence.get("decision") or "").strip()
            if nested:
                return nested
        return str(audit.get("evidence_decision") or "").strip()
    return str(meta.get("evidence_decision") or "").strip()


def _expand_round(meta: dict[str, Any]) -> int | None:
    audit = _routing_audit(meta)
    if audit:
        evidence = audit.get("evidence")
        if isinstance(evidence, dict) and evidence.get("expand_round") is not None:
            try:
                return int(evidence.get("expand_round"))
            except (TypeError, ValueError):
                return None
        if audit.get("expand_round") is not None:
            try:
                return int(audit.get("expand_round"))
            except (TypeError, ValueError):
                return None
    raw = meta.get("expand_round")
    if raw is None:
        return None
    try:
        return int(raw)
    except (TypeError, ValueError):
        return None


def _float_field(audit: dict[str, Any], *keys: str) -> float | None:
    evidence = audit.get("evidence")
    sources: list[Any] = []
    if isinstance(evidence, dict):
        sources.append(evidence)
    sources.append(audit)
    for src in sources:
        for key in keys:
            if key in src and src.get(key) is not None:
                try:
                    return float(src.get(key))
                except (TypeError, ValueError):
                    continue
    return None


def _bool_field(audit: dict[str, Any], key: str) -> bool | None:
    evidence = audit.get("evidence")
    if isinstance(evidence, dict) and key in evidence:
        return bool(evidence.get(key))
    if key in audit:
        return bool(audit.get(key))
    return None


def _str_field(audit: dict[str, Any], key: str) -> str:
    evidence = audit.get("evidence")
    if isinstance(evidence, dict):
        nested = str(evidence.get(key) or "").strip()
        if nested:
            return nested
    return str(audit.get(key) or "").strip()


def _topology(data: dict[str, Any]) -> str:
    eng = data.get("engine_diagnosis") or {}
    if isinstance(eng, dict):
        topo = eng.get("pipeline_topology") or eng.get("topology")
        if topo:
            return str(topo)
    art = data.get("artifact") or {}
    if isinstance(art, str):
        try:
            art = json.loads(art)
        except json.JSONDecodeError:
            art = {}
    if isinstance(art, dict):
        eng = art.get("engine_diagnosis") or {}
        if isinstance(eng, dict):
            return str(eng.get("pipeline_topology") or eng.get("topology") or "")
    return ""


def _is_b_row(
    *,
    source: str,
    ev_reason: str,
    candidate_count: int,
    hit_count: int,
) -> bool:
    return (
        source == "obligation_ipc"
        and ev_reason == "low_routing_confidence"
        and candidate_count >= 1
        and hit_count >= 1
    )


def _is_recoverable(
    *,
    max_score: float | None,
    topic_match: bool | None,
    topic_reason: str,
    min_score: float = _EVIDENCE_MIN_SCORE,
) -> bool:
    """Uses persisted audit topic fields only — never recomputes topic gate."""
    if max_score is None or max_score < min_score:
        return False
    if topic_match is not True:
        return False
    return topic_reason == "domain_overlap"


def _decide(b_count: int, recoverable_count: int) -> tuple[str, str]:
    if b_count < _MIN_B_FOR_DECISION:
        return (
            "UNDERPOWERED",
            f"B_count={b_count} < {_MIN_B_FOR_DECISION}; add contract before GO/GRAY/NO-GO",
        )
    if recoverable_count == 0:
        return "NO-GO", f"B_count={b_count} recoverable=0"
    fraction = recoverable_count / b_count
    if fraction >= 0.25:
        return (
            "GO",
            f"recoverable/B={recoverable_count}/{b_count}={fraction:.3f} >= 0.25",
        )
    return (
        "GRAY",
        f"recoverable/B={recoverable_count}/{b_count}={fraction:.3f} in (0, 0.25)",
    )


def dump_ipc_reasons(archive: Path) -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    by_class: Counter[str] = Counter()
    by_evidence_reason: Counter[str] = Counter()
    by_source: Counter[str] = Counter()
    by_case: Counter[str] = Counter()
    stuck_expand = 0
    obligation_path = 0
    section_path = 0
    b_rows: list[dict[str, Any]] = []
    routing_skip_a = 0
    routing_skip_b = 0

    for path in sorted(archive.glob("*.json")):
        if path.name in (
            "multi_contract_pcov_summary.json",
            "ungrounded_dump.json",
            "b3_triage.json",
            "ipc_reasons_dump.json",
            "vsa_gate_summary.json",
            "w5b2_s0_decision.json",
        ):
            continue
        if "summary" in path.name and "smoke" not in path.name:
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(data, dict):
            continue
        case_id = _case_id_from_path(path)
        topology = _topology(data)
        for finding in _findings_from_payload(data):
            status = str(finding.get("status") or "")
            if status != "INSUFFICIENT_POLICY_CONTEXT":
                continue
            meta = finding.get("metadata") if isinstance(finding.get("metadata"), dict) else {}
            audit = _routing_audit(meta)
            ipc_class = str(meta.get("ipc_reason_class") or "unknown")
            ev_reason = _evidence_reason(meta) or "(none)"
            ev_decision = _evidence_decision(meta) or "(none)"
            expand_round = _expand_round(meta)
            source = str(meta.get("source") or meta.get("finding_source") or "(none)")
            candidate_ids = list(audit.get("candidate_doc_ids") or [])
            candidate_count = len(candidate_ids)
            hit_count_raw = audit.get("hit_count")
            try:
                hit_count = int(hit_count_raw) if hit_count_raw is not None else 0
            except (TypeError, ValueError):
                hit_count = 0
            max_score = _float_field(audit, "max_relevance_score")
            concept_overlap = _float_field(audit, "concept_overlap_score")
            topic_match = _bool_field(audit, "topic_match")
            topic_reason = _str_field(audit, "topic_match_reason")
            off_topic = _bool_field(audit, "off_topic")
            titles = list(audit.get("candidate_titles") or [])[:3]

            by_class[ipc_class] += 1
            by_evidence_reason[ev_reason] += 1
            by_source[source] += 1
            by_case[case_id] += 1
            if ev_decision == "expand":
                stuck_expand += 1
            src_l = source.lower()
            if "obligation" in src_l or "routing" in src_l:
                obligation_path += 1
            elif "section" in src_l or "playbook" in src_l or "coverage" in src_l:
                section_path += 1

            if (
                source == "obligation_ipc"
                and ev_reason == "routing_or_skip"
                and candidate_count == 0
            ):
                routing_skip_a += 1
            if _is_b_row(
                source=source,
                ev_reason=ev_reason,
                candidate_count=candidate_count,
                hit_count=hit_count,
            ):
                routing_skip_b += 1
                recoverable = _is_recoverable(
                    max_score=max_score,
                    topic_match=topic_match,
                    topic_reason=topic_reason,
                )
                b_rows.append(
                    {
                        "case_id": case_id,
                        "finding_id": finding.get("finding_id"),
                        "dimension_label": finding.get("dimension_label"),
                        "max_relevance_score": max_score,
                        "concept_overlap_score": concept_overlap,
                        "candidate_titles": titles,
                        "topic_match": topic_match,
                        "topic_match_reason": topic_reason,
                        "off_topic": off_topic,
                        "hit_count": hit_count,
                        "candidate_count": candidate_count,
                        "recoverable": recoverable,
                        "scores_present": max_score is not None and topic_match is not None,
                    }
                )

            rows.append(
                {
                    "case_id": case_id,
                    "finding_id": finding.get("finding_id"),
                    "dimension_label": finding.get("dimension_label"),
                    "ipc_reason_class": ipc_class,
                    "evidence_reason": ev_reason,
                    "evidence_decision": ev_decision,
                    "expand_round": expand_round,
                    "source": source,
                    "topology": topology,
                    "max_relevance_score": max_score,
                    "topic_match_reason": topic_reason or None,
                    "off_topic": off_topic,
                }
            )

    b_count = len(b_rows)
    recoverable_count = sum(1 for row in b_rows if row.get("recoverable"))
    scores_missing = sum(1 for row in b_rows if not row.get("scores_present"))
    decision, rationale = _decide(b_count, recoverable_count)
    if scores_missing:
        decision = "UNDERPOWERED"
        rationale = (
            f"{scores_missing}/{b_count} B rows lack persisted max_score/topic fields — "
            "re-run live mini with Slice-0 audit enrich before GO/GRAY/NO-GO "
            f"(raw would have been: {rationale})"
        )

    fraction = (recoverable_count / b_count) if b_count else None
    return {
        "archive": str(archive.resolve()),
        "total_ipc": len(rows),
        "by_ipc_reason_class": dict(by_class),
        "by_evidence_reason": dict(by_evidence_reason),
        "by_source": dict(by_source),
        "by_case": dict(by_case),
        "stuck_expand_final": stuck_expand,
        "obligation_path_est": obligation_path,
        "section_path_est": section_path,
        "routing_skip_A": routing_skip_a,
        "routing_skip_B": routing_skip_b,
        "B_count": b_count,
        "recoverable_count": recoverable_count,
        "recoverable_fraction": fraction,
        "B_rows": b_rows,
        "decision": decision,
        "decision_rationale": rationale,
        "note": (
            "W5b-2 Slice-0: uses persisted routing_audit topic/score fields only "
            "(does not recompute topic gate). Decision needs B_count>=6."
        ),
        "rows": rows,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Default: <archive>/ipc_reasons_dump.json",
    )
    args = parser.parse_args()
    archive = args.archive
    if not archive.is_dir():
        raise SystemExit(f"archive not a directory: {archive}")
    out = args.out or (archive / "ipc_reasons_dump.json")
    report = dump_ipc_reasons(archive)
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    decision_path = archive / "w5b2_s0_decision.json"
    decision_path.write_text(
        json.dumps(
            {
                "decision": report["decision"],
                "decision_rationale": report["decision_rationale"],
                "B_count": report["B_count"],
                "recoverable_count": report["recoverable_count"],
                "recoverable_fraction": report["recoverable_fraction"],
                "routing_skip_A": report["routing_skip_A"],
                "routing_skip_B": report["routing_skip_B"],
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"total_ipc={report['total_ipc']}")
    print(f"by_ipc_reason_class={report['by_ipc_reason_class']}")
    print(f"by_evidence_reason={report['by_evidence_reason']}")
    print(f"stuck_expand_final={report['stuck_expand_final']}")
    print(f"routing_skip_A={report['routing_skip_A']} routing_skip_B={report['routing_skip_B']}")
    print(
        f"B_count={report['B_count']} recoverable={report['recoverable_count']} "
        f"fraction={report['recoverable_fraction']}"
    )
    print(f"decision={report['decision']} :: {report['decision_rationale']}")
    print(f"wrote={out}")
    print(f"decision_file={decision_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
