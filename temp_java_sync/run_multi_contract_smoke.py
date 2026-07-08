#!/usr/bin/env python3
"""Multi-contract smoke: VRA (SSA+VSA) + Xecurify NDA + Acme NDA — direct MCP."""

from __future__ import annotations

import asyncio
import json
import os
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from bootstrap_env import apply_golden_review_defaults, load_env, setup_pythonpath

load_env()
os.environ.setdefault("GOLDEN_LLM_PROFILE_FORCE", "true")
os.environ.setdefault("REVIEW_PIPELINE_MODE", "serial_hybrid")
apply_golden_review_defaults()
setup_pythonpath()

from document_core.schemas.compliance import ComplianceStatus  # noqa: E402
from e2e_harness import contract_fixture_to_text, policy_fixture_to_sync  # noqa: E402
from review_agent.clients.document_client import DocumentMCPClient  # noqa: E402
from review_agent.reports.generator import render_markdown_report  # noqa: E402
from review_agent.services.review_coverage_summary import summarize_review_coverage  # noqa: E402
from review_scope import policy_document_ids_from_sync  # noqa: E402
from run_live_contract_battery import _run_direct_review  # noqa: E402
from run_vra_vendor_suite import VraCase, _load_case, _vra_assertions  # noqa: E402
from sync_service import sync_policies_only  # noqa: E402

ROOT = Path(__file__).resolve().parent
FIXTURES = ROOT / "fixtures"
VRA_FIXTURES = FIXTURES / "vra"
OUTPUTS = ROOT / "outputs"


@dataclass(frozen=True)
class SimpleCase:
    case_id: str
    tenant_id: str
    contract_title: str
    contract_type: str
    contract_text: str
    query: str
    output_name: str
    policies: list[dict[str, Any]]


def _load_xecurify_case() -> SimpleCase:
    data = json.loads((FIXTURES / "xecurify_e2e.json").read_text(encoding="utf-8"))
    return SimpleCase(
        case_id="xecurify_nda",
        tenant_id=str(data.get("tenant_id") or "xecurify-demo"),
        contract_title="Mutual NDA - Xecurify / Recipient",
        contract_type="nda",
        contract_text=str(data.get("contract_text") or "").strip() + "\n",
        query=(
            "Review this mutual NDA against our Code of Conduct, data retention, "
            "security, and privacy policies"
        ),
        output_name="xecurify_nda_pcov_smoke.json",
        policies=list(data.get("policies") or []),
    )


def _load_acme_nda_case() -> SimpleCase:
    contract_path = FIXTURES / "acme_nda" / "acme_cloudvendor_nda.json"
    contract = json.loads(contract_path.read_text(encoding="utf-8"))
    policy_paths = [
        FIXTURES / "acme_nda" / "policies" / "ms_liability.json",
        FIXTURES / "acme_nda" / "policies" / "ms_indemnity.json",
        FIXTURES / "acme_nda" / "policies" / "ms_confidentiality.json",
    ]
    policies = [
        policy_fixture_to_sync(json.loads(path.read_text(encoding="utf-8")))
        for path in policy_paths
        if path.is_file()
    ]
    return SimpleCase(
        case_id="acme_nda",
        tenant_id=str(contract.get("tenant_id") or "acme-nda-clean"),
        contract_title=str(contract.get("title") or "Mutual NDA — Acme Corp / CloudVendor Inc."),
        contract_type=str(contract.get("contract_type") or "nda"),
        contract_text=contract_fixture_to_text(contract),
        query="Review this mutual NDA against liability, indemnification, and confidentiality policies",
        output_name="acme_nda_pcov_smoke.json",
        policies=policies,
    )


def _summarize_review(review: dict[str, Any]) -> dict[str, Any]:
    from document_core.schemas.compliance import ReviewReport

    artifact = review.get("artifact") or {}
    sections = artifact.get("sections") or []
    findings = review.get("findings") or []
    stats = artifact.get("compliance_stats") or {}
    report_raw = review.get("report") or {}
    try:
        report = ReviewReport.model_validate(report_raw)
    except Exception:
        report = ReviewReport(
            tenant_id=str(review.get("tenant_id") or ""),
            contract_document_id=review.get("contract_document_id"),
            contract_title=str(review.get("contract_title") or ""),
            findings=[],
        )
    coverage = summarize_review_coverage(report=report, artifact=None)
    coverage.sections_reviewable = len(sections)
    coverage.sections_compared = int(stats.get("compare_items") or stats.get("sections_with_policy") or 0)
    coverage.sections_degraded = len(artifact.get("degraded_sections") or [])
    coverage.rate_limit_events = int(stats.get("llm_rate_limit_events") or 0)
    md = review.get("summary_markdown") or ""
    if not md and report_raw:
        md = render_markdown_report(report)
    incomplete = "**REVIEW INCOMPLETE:**" in md or coverage.is_incomplete
    nc = sum(1 for f in findings if f.get("status") == ComplianceStatus.NON_COMPLIANT.value)
    critical = sum(
        1
        for f in findings
        if f.get("severity") in ("critical", "CRITICAL") or f.get("severity") == "critical"
    )
    ipc = sum(
        1
        for f in findings
        if f.get("status") == ComplianceStatus.INSUFFICIENT_POLICY_CONTEXT.value
    )
    return {
        "sections": len(sections),
        "findings": len(findings),
        "nc": nc,
        "critical": critical,
        "ipc": ipc,
        "degraded": coverage.sections_degraded,
        "rate_limits": coverage.rate_limit_events,
        "incomplete": incomplete,
        "elapsed_s": review.get("vra_smoke_elapsed_seconds") or review.get("elapsed_seconds"),
        "policy_recs": len(coverage.policy_recommendations),
    }


async def _run_simple_case(client: DocumentMCPClient, case: SimpleCase) -> tuple[int, dict[str, Any]]:
    print(
        f"\n=== case={case.case_id} tenant={case.tenant_id} "
        f"contract={case.contract_title!r} policies={len(case.policies)} ==="
    )
    sync = await sync_policies_only(
        client,
        tenant_id=case.tenant_id,
        policies=[policy_fixture_to_sync(p) for p in case.policies],
        replace_policies=True,
    )
    policy_ids = policy_document_ids_from_sync(sync)
    if not policy_ids:
        print(f"ERROR: no policy ids for {case.case_id}", file=sys.stderr)
        return 1, {}

    started = time.time()
    review = await _run_direct_review(
        client,
        tenant=case.tenant_id,
        contract_text=case.contract_text,
        contract_title=case.contract_title,
        contract_type=case.contract_type,
        query=case.query,
        policy_document_ids=policy_ids,
    )
    elapsed = round(time.time() - started, 1)
    review["vra_smoke_elapsed_seconds"] = elapsed
    review["vra_case_id"] = case.case_id
    out_path = OUTPUTS / case.output_name
    out_path.write_text(json.dumps(review, indent=2), encoding="utf-8")
    summary = _summarize_review(review)
    print(
        f"elapsed={elapsed}s sections={summary['sections']} findings={summary['findings']} "
        f"nc={summary['nc']} critical={summary['critical']} ipc={summary['ipc']} "
        f"degraded={summary['degraded']} rate_limits={summary['rate_limits']} "
        f"incomplete={summary['incomplete']}"
    )
    print(f"wrote {out_path}")
    return 0, {**review, "_summary": summary}


async def _run_vra_case(client: DocumentMCPClient, case: VraCase) -> tuple[int, dict[str, Any]]:
    from run_vra_vendor_suite import _run_case

    code, review = await _run_case(client, case)
    if review:
        review["_summary"] = _summarize_review(review)
    return code, review


async def main() -> int:
    base_url = os.environ.get("DOCUMENT_SERVER_URL", "http://localhost:8003")
    client = DocumentMCPClient(base_url)

    cases: list[tuple[str, Any]] = [
        ("vra", _load_case(VRA_FIXTURES / "ssa_e2e.json")),
        ("vra", _load_case(VRA_FIXTURES / "vsa_e2e.json")),
        ("simple", _load_xecurify_case()),
        ("simple", _load_acme_nda_case()),
    ]

    results: list[dict[str, Any]] = []
    exit_code = 0
    for kind, case in cases:
        if kind == "vra":
            code, review = await _run_vra_case(client, case)
        else:
            code, review = await _run_simple_case(client, case)
        if code != 0:
            exit_code = code
        if review:
            results.append(
                {
                    "case_id": case.case_id,
                    "tenant": case.tenant_id,
                    "title": case.contract_title,
                    **(review.get("_summary") or {}),
                    "exit_code": code,
                }
            )

    print("\n" + "=" * 72)
    print("MULTI-CONTRACT SMOKE SUMMARY")
    print("=" * 72)
    print(
        f"{'Case':<16} {'Secs':>6} {'Sec':>4} {'Find':>5} {'NC':>4} "
        f"{'Crit':>5} {'IPC':>4} {'Deg':>4} {'429':>4} {'Inc':>5}"
    )
    print("-" * 72)
    for row in results:
        print(
            f"{row['case_id']:<16} "
            f"{row.get('elapsed_s') or 0:>6.0f} "
            f"{row.get('sections', 0):>4} "
            f"{row.get('findings', 0):>5} "
            f"{row.get('nc', 0):>4} "
            f"{row.get('critical', 0):>5} "
            f"{row.get('ipc', 0):>4} "
            f"{row.get('degraded', 0):>4} "
            f"{row.get('rate_limits', 0):>4} "
            f"{'Y' if row.get('incomplete') else 'N':>5}"
        )
    summary_path = OUTPUTS / "multi_contract_pcov_summary.json"
    summary_path.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(f"\nWrote {summary_path}")
    return exit_code


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
