"""Dump Phase7 ungrounded findings for Wave 5 grounding triage (PR-G0)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from review_agent.services.grounding_metrics import is_cite_ungrounded


_META_KEYS = (
    "quote_repair_used",
    "grounding_repair_attempted",
    "grounding_anchor_used",
    "grounding_section_mismatch",
    "grounding_matched_section_id",
    "quote_validated_at_compare",
    "policy_quote_populated",
    "policy_populate_skip_reason",
    "policy_populate_mcp_fail",
    "verdict_downgrade_reason",
    "prior_status",
    "grounding_failed",
    "grounding_failed_side",
    "grounding_empty_section",
    "grounding_section_missing",
    "grounding_section_blank_text",
    "prior_policy_section_id",
    "prior_contract_section_id",
    "grounding_section_resolved_to",
    "grounding_section_resolve_reason",
    "b3_anchor_count",
    "b3_repair_count",
    "b3_compare_validated_repair_unlocked",
    "b3_repair_skipped_reason",
    "gap_type",
    "drop_reason",
)


def _findings_from_payload(data: dict[str, Any]) -> list[dict[str, Any]]:
    findings = data.get("findings")
    if isinstance(findings, list):
        return [f for f in findings if isinstance(f, dict)]
    report = data.get("report") or {}
    findings = report.get("findings")
    if isinstance(findings, list):
        return [f for f in findings if isinstance(f, dict)]
    return []


def _ops_counters(data: dict[str, Any]) -> dict[str, Any]:
    for key in ("compliance_stats", "ops"):
        block = data.get(key)
        if isinstance(block, dict):
            return {
                k: block.get(k)
                for k in (
                    "quote_repair_attempts",
                    "quote_repair_success",
                    "quote_repair_batch_calls",
                    "quote_repair_quota_skipped",
                    "ungrounded_count",
                )
                if block.get(k) is not None
            }
    art = data.get("artifact") or {}
    block = art.get("compliance_stats") if isinstance(art, dict) else None
    if isinstance(block, dict):
        return {
            k: block.get(k)
            for k in (
                "quote_repair_attempts",
                "quote_repair_success",
                "quote_repair_batch_calls",
                "quote_repair_quota_skipped",
                "ungrounded_count",
            )
            if block.get(k) is not None
        }
    return {}


def _bucket(f: dict[str, Any]) -> str:
    cq = (f.get("contract_quote") or "").strip()
    pq = (f.get("policy_quote") or "").strip()
    meta = f.get("metadata") or {}
    if not cq and not pq:
        return "B1_empty_quote"
    if meta.get("verdict_downgrade_reason") == "missing_policy_quote" or (
        not pq and meta.get("quote_validated_at_compare")
    ):
        return "B2_missing_policy_quote"
    if meta.get("grounding_section_mismatch"):
        return "B4_section_mismatch"
    # B3 family: MCP fail with quote present — split by side when known.
    side = meta.get("grounding_failed_side")
    if side == "policy":
        return "B3_policy_mcp_fail"
    if side == "both":
        return "B3_both_mcp_fail"
    if side == "contract":
        return "B3_contract_mcp_fail"
    return "B3_mcp_fail"


def _failed_side(f: dict[str, Any]) -> str:
    """Heuristic failed side for B3 triage (contract / policy / both / unknown)."""
    meta = f.get("metadata") or {}
    explicit = meta.get("grounding_failed_side")
    if explicit in ("contract", "policy", "both"):
        return str(explicit)
    cq = (f.get("contract_quote") or "").strip()
    pq = (f.get("policy_quote") or "").strip()
    if meta.get("grounding_orphan_policy_quote"):
        return "policy"
    if meta.get("policy_populate_mcp_fail") and meta.get("grounding_failed"):
        return "both" if cq else "policy"
    if meta.get("verdict_downgrade_reason") == "missing_policy_quote":
        return "policy"
    if cq and not pq:
        return "contract"
    if pq and not cq:
        return "policy"
    if cq and pq:
        return "unknown"
    return "unknown"


def _extract_meta(meta: dict[str, Any]) -> dict[str, Any]:
    """Legacy keys + B3-R7 contract_grounding_* / policy_grounding_* dual-writes."""
    out = {k: meta.get(k) for k in _META_KEYS if k in meta}
    for key, value in meta.items():
        if key.startswith(("contract_grounding_", "policy_grounding_")):
            out[key] = value
    return out


def _row(case_id: str, f: dict[str, Any]) -> dict[str, Any]:
    meta = f.get("metadata") or {}
    cq = f.get("contract_quote") or ""
    pq = f.get("policy_quote") or ""
    return {
        "case_id": case_id,
        "finding_id": f.get("finding_id"),
        "dimension_label": f.get("dimension_label"),
        "status": f.get("status"),
        "contract_section_id": f.get("contract_section_id"),
        "policy_section_id": f.get("policy_section_id"),
        "contract_quote_len": len(cq),
        "policy_quote_len": len(pq),
        "contract_quote_head": cq[:120],
        "policy_quote_head": pq[:120],
        "bucket": _bucket(f),
        "failed_side": _failed_side(f),
        "meta": _extract_meta(meta if isinstance(meta, dict) else {}),
    }


def dump_archive(archive_dir: Path) -> dict[str, Any]:
    cases: list[dict[str, Any]] = []
    rows: list[dict[str, Any]] = []
    for path in sorted(archive_dir.glob("*_smoke.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        case_id = path.stem.replace("_pcov_smoke", "").replace("_vra_smoke", "")
        findings = _findings_from_payload(data)
        ung = [f for f in findings if is_cite_ungrounded(f)]
        cases.append(
            {
                "file": path.name,
                "case_id": case_id,
                "ungrounded": len(ung),
                "ops": _ops_counters(data),
            }
        )
        for f in ung:
            rows.append(_row(case_id, f))
    by_bucket: dict[str, int] = {}
    for r in rows:
        by_bucket[r["bucket"]] = by_bucket.get(r["bucket"], 0) + 1
    return {
        "archive": str(archive_dir.resolve()),
        "total_ungrounded": len(rows),
        "by_bucket": by_bucket,
        "cases": cases,
        "findings": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--archive-dir",
        type=Path,
        required=True,
        help="Phase7 output directory (contains *_smoke.json)",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Write JSON report here (default: <archive>/ungrounded_dump.json)",
    )
    args = parser.parse_args()
    archive = args.archive_dir
    if not archive.is_dir():
        raise SystemExit(f"archive not found: {archive}")
    report = dump_archive(archive)
    out = args.output or (archive / "ungrounded_dump.json")
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"total_ungrounded={report['total_ungrounded']}")
    print(f"by_bucket={report['by_bucket']}")
    print(f"wrote={out}")


if __name__ == "__main__":
    main()
