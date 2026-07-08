#!/usr/bin/env python3
"""VRA vendor suite — SSA (mini policies) + VSA (full policies), direct MCP."""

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
from e2e_harness import policy_fixture_to_sync  # noqa: E402
from review_agent.clients.document_client import DocumentMCPClient  # noqa: E402
from review_scope import policy_document_ids_from_sync  # noqa: E402
from run_live_contract_battery import _run_direct_review  # noqa: E402
from sync_service import sync_policies_only  # noqa: E402

ROOT = Path(__file__).resolve().parent
FIXTURES = ROOT / "fixtures" / "vra"
OUTPUTS = ROOT / "outputs"


@dataclass(frozen=True)
class VraCase:
    case_id: str
    tenant_id: str
    contract_title: str
    contract_type: str
    contract_text: str
    query: str
    output_name: str
    min_sections: int
    max_sections: int | None
    forbidden_section_ids: frozenset[str]
    min_nc: int
    policies: list[dict[str, Any]]


def _load_case(manifest_path: Path) -> VraCase:
    raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    contract_path = FIXTURES / str(raw["contract_path"])
    contract_text = contract_path.read_text(encoding="utf-8").strip() + "\n"
    policies: list[dict[str, Any]] = []
    for entry in raw.get("policies") or []:
        policy_path = FIXTURES / str(entry["path"])
        policies.append(
            {
                "policy_ref": entry["policy_ref"],
                "title": entry["title"],
                "policy_type": entry.get("policy_type") or "vendor",
                "text": policy_path.read_text(encoding="utf-8").strip(),
            }
        )
    return VraCase(
        case_id=str(raw["id"]),
        tenant_id=str(raw["tenant_id"]),
        contract_title=str(raw["contract_title"]),
        contract_type=str(raw["contract_type"]),
        contract_text=contract_text,
        query=str(raw["query"]),
        output_name=str(raw["output"]),
        min_sections=int(raw.get("min_sections") or 1),
        max_sections=int(raw["max_sections"]) if raw.get("max_sections") else None,
        forbidden_section_ids=frozenset(raw.get("forbidden_section_ids") or []),
        min_nc=int(raw.get("min_nc") or 0),
        policies=policies,
    )


def _vra_assertions(case: VraCase, review: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    artifact = review.get("artifact") or {}
    sections = artifact.get("sections") or []
    section_ids = [row.get("section_id") for row in sections]

    if len(sections) < case.min_sections:
        errors.append(f"expected >={case.min_sections} sections, got {len(sections)}")
    if case.max_sections is not None and len(sections) > case.max_sections:
        errors.append(f"expected <={case.max_sections} sections, got {len(sections)} ids={section_ids}")

    for forbidden in case.forbidden_section_ids:
        if forbidden in section_ids:
            errors.append(f"forbidden catch-all section present: {forbidden}")

    findings = review.get("findings") or []
    by_section_quote: dict[tuple[str, str], set[str]] = {}
    nc_count = 0
    for finding in findings:
        status = finding.get("status")
        if status == ComplianceStatus.NON_COMPLIANT.value:
            nc_count += 1
        sid = finding.get("contract_section_id") or ""
        quote = (finding.get("contract_quote") or "").strip()
        if not quote:
            continue
        key = (sid, quote[:80])
        by_section_quote.setdefault(key, set()).add(status)

    for key, statuses in by_section_quote.items():
        if (
            ComplianceStatus.NON_COMPLIANT.value in statuses
            and ComplianceStatus.COMPLIANT.value in statuses
        ):
            errors.append(f"NC+COMPLIANT on same quote: section={key[0]}")

    if nc_count < case.min_nc:
        errors.append(f"expected >={case.min_nc} NON_COMPLIANT finding(s), got {nc_count}")

    return errors


async def _run_case(client: DocumentMCPClient, case: VraCase) -> tuple[int, dict[str, Any]]:
    print(
        f"\n=== VRA case={case.case_id} tenant={case.tenant_id} "
        f"contract={case.contract_title!r} chars={len(case.contract_text)} "
        f"policies={len(case.policies)} ==="
    )

    sync = await sync_policies_only(
        client,
        tenant_id=case.tenant_id,
        policies=[policy_fixture_to_sync(p) for p in case.policies],
        replace_policies=True,
    )
    sync_path = OUTPUTS / f"sync_{case.tenant_id}.json"
    sync_path.write_text(json.dumps(sync, indent=2), encoding="utf-8")

    policy_ids = policy_document_ids_from_sync(sync)
    if not policy_ids:
        print(f"ERROR: no policy ids after sync for {case.case_id}", file=sys.stderr)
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

    artifact = review.get("artifact") or {}
    sections = artifact.get("sections") or []
    section_ids = [row.get("section_id") for row in sections]
    findings = review.get("findings") or []
    nc = [f for f in findings if f.get("status") == ComplianceStatus.NON_COMPLIANT.value]
    stats = artifact.get("compliance_stats") or {}

    print(f"elapsed={elapsed}s sections={len(section_ids)} ids={section_ids[:12]}{'...' if len(section_ids)>12 else ''}")
    print(
        f"findings={len(findings)} nc={len(nc)} "
        f"extract_dedupe_removed={stats.get('extract_dedupe_removed', 0)} "
        f"arbitration_removed={stats.get('finding_arbitration_removed', 0)}"
    )

    errors = _vra_assertions(case, review)
    if errors:
        print(f"ASSERTIONS FAILED ({case.case_id}):", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        print(f"Wrote {out_path}", file=sys.stderr)
        return 2, review

    print(f"PASS {case.case_id} — wrote {out_path}")
    for finding in nc[:5]:
        print(
            f"  NC: §{finding.get('contract_section_id')} — {finding.get('dimension_label')}"
        )
    return 0, review


async def main() -> int:
    manifests = [FIXTURES / "ssa_e2e.json", FIXTURES / "vsa_e2e.json"]
    for path in manifests:
        if not path.is_file():
            print(f"ERROR: missing manifest {path}", file=sys.stderr)
            return 1

    base_url = os.environ.get("DOCUMENT_SERVER_URL", "http://localhost:8003")
    client = DocumentMCPClient(base_url)

    exit_code = 0
    for manifest in manifests:
        case = _load_case(manifest)
        code, _ = await _run_case(client, case)
        if code != 0:
            exit_code = code

    if exit_code == 0:
        print("\n=== VRA VENDOR SUITE: ALL PASS ===")
    return exit_code


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
