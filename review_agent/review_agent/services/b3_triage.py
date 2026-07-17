"""B3-R0 triage classifiers + optional live MCP spot-check (WAVE_5_B3_PLAN)."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any
from uuid import UUID

from document_core.schemas.chunk import GetSectionRequest, GroundingCheckRequest
from review_agent.clients.document_client import DocumentMCPClient
from review_agent.services.quote_validate import (
    anchor_quote_in_haystack,
    quote_is_substring,
)


def classify_b3_sub(row: dict[str, Any]) -> str:
    """Decision tree from WAVE_5_B3_PLAN rev 1.3 (offline dump meta)."""
    meta = row.get("meta") or {}
    bucket = row.get("bucket") or ""
    cq_len = int(row.get("contract_quote_len") or 0)
    head = (row.get("contract_quote_head") or "").lstrip()

    if bucket == "B4_section_mismatch" or meta.get("grounding_section_mismatch"):
        return "B4"
    if bucket == "B2_missing_policy_quote":
        return "B2"
    if bucket == "B1_empty_quote" or cq_len == 0:
        return "B1"
    if meta.get("grounding_empty_section") or meta.get("grounding_section_missing") or meta.get(
        "grounding_section_blank_text"
    ):
        # R10: prefer precise empty-section subtype when meta is split.
        if meta.get("grounding_section_resolve_reason") == "ambiguous":
            return "B3_section_ambiguous"
        if meta.get("grounding_section_missing"):
            return "B3_section_missing"
        if meta.get("grounding_section_blank_text"):
            return "B3_section_blank"
        return "B3_empty_section"

    repair_attempted = bool(
        meta.get("grounding_repair_attempted") or meta.get("quote_repair_used")
    )
    anchor_used = bool(meta.get("grounding_anchor_used"))
    compare_validated = bool(meta.get("quote_validated_at_compare"))
    unlocked = bool(meta.get("b3_compare_validated_repair_unlocked"))
    anchor_count = int(meta.get("b3_anchor_count") or 0)
    repair_count = int(meta.get("b3_repair_count") or 0)

    if head.startswith(("•", "-", "*", "·")) or head[:2] in ("• ", "- ", "* "):
        if repair_attempted:
            return "B3b_or_B3f"
        return "B3f"

    if repair_attempted or repair_count >= 1:
        return "B3b"

    if compare_validated and not repair_attempted:
        if unlocked:
            return "B3a_or_B3e"
        if anchor_used or anchor_count >= 1:
            return "B3c"
        return "B3c"

    if anchor_used or anchor_count >= 1:
        return "B3a"

    return "B3a_or_B3e"


def triage_dump(dump: dict[str, Any]) -> dict[str, Any]:
    findings = dump.get("findings") or dump.get("rows") or []
    rows_out: list[dict[str, Any]] = []
    for row in findings:
        if not isinstance(row, dict):
            continue
        sub = classify_b3_sub(row)
        rows_out.append(
            {
                "case_id": row.get("case_id"),
                "finding_id": row.get("finding_id"),
                "dimension_label": row.get("dimension_label"),
                "bucket": row.get("bucket"),
                "failed_side": row.get("failed_side"),
                "b3_sub": sub,
                "contract_quote_len": row.get("contract_quote_len"),
                "policy_quote_len": row.get("policy_quote_len"),
                "meta": row.get("meta") or {},
            }
        )

    by_sub = dict(Counter(r["b3_sub"] for r in rows_out))
    b3_rows = [r for r in rows_out if str(r["b3_sub"]).startswith("B3")]
    fixable = sum(
        1
        for r in b3_rows
        if r["b3_sub"] in ("B3a", "B3c", "B3b", "B3f", "B3b_or_B3f")
    )
    b3ac = sum(1 for r in b3_rows if r["b3_sub"] in ("B3a", "B3c"))
    n_b3 = len(b3_rows)
    provisional_gate = (n_b3 > 0 and (b3ac / n_b3) >= 0.5) or b3ac >= 3

    r10_resolved = sum(
        1
        for r in rows_out
        if (r.get("meta") or {}).get("grounding_section_resolved_to")
    )
    r10_ambiguous = sum(
        1
        for r in rows_out
        if (r.get("meta") or {}).get("grounding_section_resolve_reason") == "ambiguous"
    )
    empty_section_subs = (
        "B3_empty_section",
        "B3_section_missing",
        "B3_section_blank",
        "B3_section_ambiguous",
    )
    empty_section_n = sum(1 for r in rows_out if r["b3_sub"] in empty_section_subs)

    return {
        "archive": dump.get("archive"),
        "total_ungrounded": dump.get("total_ungrounded", len(rows_out)),
        "by_b3_sub": by_sub,
        "b3_count": n_b3,
        "b3a_plus_b3c": b3ac,
        "fixable_estimate": fixable,
        "provisional_code_gate_pass": provisional_gate,
        "r10_section_resolved_in_dump": r10_resolved,
        "r10_section_ambiguous": r10_ambiguous,
        "empty_section_count": empty_section_n,
        "note": (
            "≥3 / 50% gate is provisional on n=9 yardstick only; "
            "do not claim B3c dominant until NOW-5 broader suite. "
            "R10 empty-section subtypes: B3_section_missing|blank|ambiguous."
        ),
        "rows": rows_out,
    }


def _case_id_from_smoke_path(path: Path) -> str:
    return path.stem.replace("_pcov_smoke", "").replace("_vra_smoke", "")


def _findings_from_payload(data: dict[str, Any]) -> list[dict[str, Any]]:
    findings = data.get("findings")
    if isinstance(findings, list):
        return [f for f in findings if isinstance(f, dict)]
    report = data.get("report") or {}
    findings = report.get("findings")
    if isinstance(findings, list):
        return [f for f in findings if isinstance(f, dict)]
    return []


def load_archive_finding_index(archive_dir: Path) -> dict[str, dict[str, Any]]:
    """Map finding_id → case context + full finding (for live MCP spot-check)."""
    index: dict[str, dict[str, Any]] = {}
    if not archive_dir.is_dir():
        return index
    for path in sorted(archive_dir.glob("*_smoke.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        case_id = _case_id_from_smoke_path(path)
        artifact = data.get("artifact") if isinstance(data.get("artifact"), dict) else {}
        tenant_id = str(artifact.get("tenant_id") or data.get("tenant_id") or "")
        contract_document_id = str(
            data.get("contract_document_id")
            or artifact.get("contract_document_id")
            or ""
        )
        for finding in _findings_from_payload(data):
            fid = finding.get("finding_id")
            if not fid:
                continue
            index[str(fid)] = {
                "case_id": case_id,
                "tenant_id": tenant_id,
                "contract_document_id": contract_document_id,
                "finding": finding,
                "smoke_file": path.name,
            }
    return index


def _as_uuid(value: Any) -> UUID | None:
    if value is None or value == "":
        return None
    try:
        return UUID(str(value))
    except (ValueError, TypeError):
        return None


def _grounded_in_requested_section(check: Any, section_id: str) -> bool:
    if not getattr(check, "grounded", False):
        return False
    requested = (section_id or "").strip()
    if not requested:
        return True
    matched = (getattr(check, "section_id", None) or "").strip()
    if not matched:
        return True
    return matched == requested


async def _spotcheck_side(
    client: DocumentMCPClient,
    *,
    tenant_id: str,
    document_id: UUID | None,
    section_id: str,
    quote: str,
    verify_fn: Any,
) -> dict[str, Any]:
    """Read-only live check: get_section + substring/anchor + one verify_* call."""
    out: dict[str, Any] = {
        "section_id": section_id or None,
        "document_id": str(document_id) if document_id else None,
        "section_text_len": 0,
        "section_empty": False,
        "substring": False,
        "anchor_candidate": False,
        "mcp_grounded": False,
        "mcp_section_id": None,
        "mcp_section_match": False,
        "error": None,
    }
    q = (quote or "").strip()
    sid = (section_id or "").strip()
    if not tenant_id or not document_id or not sid or not q:
        out["error"] = "missing_ids_or_quote"
        return out
    try:
        chunk = await client.get_section(
            GetSectionRequest(
                tenant_id=tenant_id,
                document_id=document_id,
                section_id=sid,
            )
        )
        text = ""
        if chunk is not None:
            raw = getattr(chunk, "text", None)
            if isinstance(raw, str):
                text = raw.strip()
        out["section_text_len"] = len(text)
        out["section_empty"] = len(text) == 0
        if text:
            out["substring"] = quote_is_substring(q, text)
            out["anchor_candidate"] = bool(anchor_quote_in_haystack(q, text))
        check = await verify_fn(
            GroundingCheckRequest(
                tenant_id=tenant_id,
                document_id=document_id,
                quote=q,
                section_id=sid,
            )
        )
        out["mcp_grounded"] = bool(check.grounded)
        out["mcp_section_id"] = getattr(check, "section_id", None)
        out["mcp_section_match"] = _grounded_in_requested_section(check, sid)
    except Exception as exc:  # noqa: BLE001 — triage must never crash smoke archive
        out["error"] = f"{type(exc).__name__}: {exc}"
    return out


def refine_b3_sub_with_live(
    offline_sub: str,
    *,
    failed_side: str,
    live_contract: dict[str, Any] | None,
    live_policy: dict[str, Any] | None,
) -> str:
    """Refine offline label from live MCP evidence. Conservative: errors keep offline."""
    sides: list[dict[str, Any]] = []
    fs = (failed_side or "unknown").strip().lower()
    if fs in ("contract", "both", "unknown") and live_contract:
        sides.append(live_contract)
    if fs in ("policy", "both", "unknown") and live_policy:
        sides.append(live_policy)
    if not sides:
        return offline_sub
    if any(s.get("error") for s in sides):
        return offline_sub
    if any(s.get("section_empty") for s in sides):
        return "B3_empty_section"
    if all(s.get("mcp_grounded") and s.get("mcp_section_match") for s in sides):
        return "B3_live_mcp_pass"
    if offline_sub in ("B3a", "B3a_or_B3e"):
        if any(s.get("substring") or s.get("anchor_candidate") for s in sides):
            return "B3a"
        if all(
            (not s.get("substring")) and (not s.get("anchor_candidate")) for s in sides
        ):
            return "B3e"
    return offline_sub


async def enrich_triage_with_live_mcp(
    report: dict[str, Any],
    *,
    archive_dir: Path,
    client: DocumentMCPClient,
    sides: str = "failed",
) -> dict[str, Any]:
    """Attach live MCP spot-checks to triage rows (read-only; no pipeline mutation).

    ``sides``: ``failed`` (default, lowest cost) or ``both``.
    """
    index = load_archive_finding_index(archive_dir)
    live_mode = (sides or "failed").strip().lower()
    if live_mode not in ("failed", "both"):
        live_mode = "failed"

    rows = report.get("rows") or []
    live_errors = 0
    live_empty = 0
    live_pass_sides = 0
    live_pass_rows = 0
    refined = 0

    for row in rows:
        if not isinstance(row, dict):
            continue
        fid = str(row.get("finding_id") or "")
        ctx = index.get(fid)
        offline_sub = str(row.get("b3_sub") or "")
        live_contract: dict[str, Any] | None = None
        live_policy: dict[str, Any] | None = None

        if not ctx:
            row["live"] = {"error": "finding_not_in_archive"}
            live_errors += 1
            row["b3_sub_live"] = offline_sub
            continue

        finding = ctx["finding"]
        tenant_id = str(ctx.get("tenant_id") or "")
        contract_doc = _as_uuid(ctx.get("contract_document_id"))
        policy_doc = _as_uuid(finding.get("policy_document_id"))
        failed_side = str(row.get("failed_side") or "unknown")
        check_contract = live_mode == "both" or failed_side in (
            "contract",
            "both",
            "unknown",
        )
        check_policy = live_mode == "both" or failed_side in (
            "policy",
            "both",
            "unknown",
        )

        if check_contract:
            live_contract = await _spotcheck_side(
                client,
                tenant_id=tenant_id,
                document_id=contract_doc,
                section_id=str(finding.get("contract_section_id") or ""),
                quote=str(finding.get("contract_quote") or ""),
                verify_fn=client.verify_quote,
            )
        if check_policy:
            live_policy = await _spotcheck_side(
                client,
                tenant_id=tenant_id,
                document_id=policy_doc,
                section_id=str(finding.get("policy_section_id") or ""),
                quote=str(finding.get("policy_quote") or ""),
                verify_fn=client.verify_policy_quote,
            )

        live_payload: dict[str, Any] = {
            "mode": live_mode,
            "smoke_file": ctx.get("smoke_file"),
            "tenant_id": tenant_id,
        }
        if live_contract is not None:
            live_payload["contract"] = live_contract
        if live_policy is not None:
            live_payload["policy"] = live_policy
        row["live"] = live_payload

        for side in (live_contract, live_policy):
            if not side:
                continue
            if side.get("error"):
                live_errors += 1
            if side.get("section_empty"):
                live_empty += 1
            if side.get("mcp_grounded") and side.get("mcp_section_match"):
                live_pass_sides += 1

        live_sub = refine_b3_sub_with_live(
            offline_sub,
            failed_side=failed_side,
            live_contract=live_contract,
            live_policy=live_policy,
        )
        row["b3_sub_live"] = live_sub
        if live_sub == "B3_live_mcp_pass":
            live_pass_rows += 1
        if live_sub != offline_sub:
            refined += 1

    by_live = dict(Counter(str(r.get("b3_sub_live") or "") for r in rows if isinstance(r, dict)))
    report["live_mcp"] = {
        "enabled": True,
        "archive": str(archive_dir.resolve()),
        "sides": live_mode,
        "live_errors": live_errors,
        "live_empty_section": live_empty,
        "live_mcp_pass": live_pass_rows,
        "live_mcp_pass_sides": live_pass_sides,
        "refined_from_offline": refined,
        "by_b3_sub_live": by_live,
        "note": (
            "Live spot-check is read-only (get_section + verify_*). "
            "Errors keep offline b3_sub; do not treat B3_live_mcp_pass as a code fix."
        ),
    }
    return report
