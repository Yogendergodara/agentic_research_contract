#!/usr/bin/env python3
"""Phase 6 legal golden eval — committed entrypoint (rev 3).

Case 2: sync_pack_policies → real policy IDs → run_direct_case2_review.
Never uses four_case_live_battery fake UUID policy_document_ids.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

REVIEW_ROOT = Path(__file__).resolve().parents[1]
LEGAL_ROOT = REVIEW_ROOT.parents[1]
PLATFORM_SRC = LEGAL_ROOT / "legal_ai_platform" / "src"
DOC_CORE = LEGAL_ROOT / "document_core" / "src"

for p in (REVIEW_ROOT, PLATFORM_SRC, DOC_CORE):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))


def _load_review_env() -> None:
    for env_path in (
        LEGAL_ROOT / "temp_java_sync" / ".env",
        LEGAL_ROOT / "review" / "review_agent" / ".env",
        LEGAL_ROOT / "legal_ai_platform" / ".env",
    ):
        if not env_path.is_file():
            continue
        for line in env_path.read_text(encoding="utf-8").splitlines():
            s = line.strip()
            if not s or s.startswith("#") or "=" not in s:
                continue
            k, _, v = s.partition("=")
            if k.strip() and v.strip():
                os.environ.setdefault(k.strip(), v.strip())


def _indemnity_snip(text: str) -> str:
    low = text.lower()
    for needle in ("indemnif", "hold harmless", "defend", "liability", "confidential", "return", "payment", "thirty"):
        i = low.find(needle)
        if i >= 0:
            return text[max(0, i - 10) : i + 220].strip()
    return text[:220].strip()


def _topic_snip(text: str, topic: str | None) -> str:
    if not topic:
        return _indemnity_snip(text)
    low = text.lower()
    t = topic.lower()
    i = low.find(t[:8]) if len(t) >= 4 else low.find(t)
    if i >= 0:
        return text[max(0, i - 10) : i + 220].strip()
    return _indemnity_snip(text)


def _eval_profile(golden_schema: str, manifest_path: Path) -> dict[str, Any]:
    profile: dict[str, Any] = {
        "golden_schema_version": golden_schema,
        "run_at": datetime.now(timezone.utc).isoformat(),
        "review_pipeline_mode": os.environ.get("REVIEW_PIPELINE_MODE", ""),
        "llm_model_platform": os.environ.get("LLM_MODEL", ""),
        "llm_model_review": os.environ.get("LLM_MODEL", ""),
        "document_server_url": os.environ.get("DOCUMENT_SERVER_URL", ""),
        "cert_path": os.environ.get("LEGAL_GOLDEN_CERT_PATH", "dev"),
    }
    try:
        import subprocess

        sha = subprocess.check_output(
            ["git", "rev-parse", "HEAD"],
            cwd=str(REVIEW_ROOT),
            stderr=subprocess.DEVNULL,
            text=True,
        ).strip()
        if sha:
            profile["git_sha"] = sha
    except Exception:  # noqa: BLE001
        profile["git_sha"] = os.environ.get("LEGAL_GOLDEN_GIT_SHA", "")
    staging_manifest = LEGAL_ROOT / "legal_ai_platform" / "docs" / "REVIEW_LANE_STAGING_ENV.manifest.example"
    if staging_manifest.is_file():
        profile["staging_manifest_sha256"] = hashlib.sha256(staging_manifest.read_bytes()).hexdigest()[:16]
    profile["manifest_path"] = str(manifest_path)
    return profile


def _configure_golden_execute_env() -> None:
    """Wave 4b — force golden execute timeouts (mitigates R4 env 600 + R9 settings cache)."""
    if os.environ.get("LEGAL_GOLDEN_TIMEOUT_OPT_OUT", "").strip().lower() in ("1", "true", "yes"):
        from review_agent.config import get_settings

        get_settings.cache_clear()
        return
    os.environ["REVIEW_AGENT_TIMEOUT_SECONDS"] = "900"
    os.environ["REVIEW_TIMEOUT_BY_TENANT_JSON"] = json.dumps({"xecurify-demo": 1200})
    from review_agent.config import get_settings

    get_settings.cache_clear()


def _golden_timeout_for_gate(*, tenant_id: str) -> float:
    from review_agent.config import get_settings
    from review_agent.services.review_timeout import resolve_review_timeout_seconds

    settings = get_settings()
    resolved = resolve_review_timeout_seconds(
        settings=settings,
        tenant_id=tenant_id,
        context_seconds=None,
    )
    return float(resolved) if resolved else 3600.0


def _enrich_eval_profile_with_timeout(profile: dict[str, Any]) -> dict[str, Any]:
    from review_agent.config import get_settings

    settings = get_settings()
    profile["review_agent_timeout_seconds"] = settings.review_agent_timeout_seconds
    profile["review_timeout_by_tenant_json"] = settings.review_timeout_by_tenant_json
    profile["xecurify_demo_timeout_seconds"] = _golden_timeout_for_gate(tenant_id="xecurify-demo")
    return profile


async def _run_case2_direct(item: dict[str, Any], pack: Any) -> tuple[dict[str, Any], float]:
    from review_agent.services.legal_golden_runner import (
        create_document_mcp_client,
        policy_document_ids_from_sync,
        run_direct_case2_review,
        sync_pack_policies,
    )

    client = create_document_mcp_client()
    try:
        tenant = str(item.get("tenant_id") or pack.tenant_id)
        sync = await sync_pack_policies(
            client,
            tenant_id=tenant,
            policies=pack.policy_sync_bodies,
            replace_policies=True,
        )
        policy_ids = policy_document_ids_from_sync(sync)
        if not policy_ids:
            raise RuntimeError(f"sync returned no policy ids for {item['item_id']}")
        return await run_direct_case2_review(
            client,
            tenant_id=tenant,
            contract_text=pack.contract.contract_text,
            contract_title=pack.contract.contract_title,
            contract_type=pack.contract.contract_type,
            query=str(item.get("query") or ""),
            policy_document_ids=policy_ids,
        )
    finally:
        await client.aclose()


async def _run_platform_item(item: dict[str, Any], pack: Any) -> tuple[Any, float]:
    import time

    from legal_ai_platform.container import get_container, reset_container
    from legal_ai_platform.models.agent import AgentRequest, PolicyInput
    from legal_ai_platform.review_orch.intent_llm import HttpIntentLLM

    reset_container()
    container = get_container()
    router = container.registry.get("review")
    if hasattr(router, "_intent_llm"):
        timeout = float(os.environ.get("REVIEW_INTENT_LLM_TIMEOUT_SECONDS", "15"))
        router._intent_llm = HttpIntentLLM(timeout_seconds=timeout)  # type: ignore[attr-defined]

    lane = item["lane"]
    text = pack.contract.contract_text
    tid = f"legal-golden-{item['item_id']}-{uuid4().hex[:8]}"
    pasted = [PolicyInput(title=p["title"], text=p["text"]) for p in pack.policy_paste_bodies]
    query = str(item.get("query") or "")
    tenant = str(item.get("tenant_id") or pack.tenant_id)

    if lane == "contract_qa":
        req = AgentRequest(query=query, tenant_id=tenant, thread_id=tid, contract_text=text)
    elif lane == "scoped_check":
        req_spec = item.get("request") or {}
        quote = _topic_snip(text, req_spec.get("topic"))
        ctx: dict[str, Any] = {}
        if req_spec.get("use_quote", True):
            ctx["contract_quote"] = quote[:300]
        req = AgentRequest(
            query=query, tenant_id=tenant, thread_id=tid, contract_text=text, policies=pasted, context=ctx
        )
    elif lane == "adhoc_test":
        req = AgentRequest(query=query, tenant_id=tenant, thread_id=tid, contract_text=text, policies=pasted)
    else:
        raise ValueError(f"unsupported platform lane: {lane}")

    t0 = time.perf_counter()
    await asyncio.sleep(0.5)
    resp = await router.execute(req)
    return resp, time.perf_counter() - t0


async def run_eval(
    *,
    golden_path: Path,
    manifest_path: Path,
    output_dir: Path,
    execute: bool,
    item_filter: str | None,
    lane_filter: str | None,
) -> int:
    from review_agent.services.legal_golden_loader import load_manifest, resolve_pack, validate_golden_fixture_pointers
    from review_agent.services.legal_golden_scorer import (
        StructuralScore,
        build_findings_diag,
        build_structural_scorecard,
        score_direct_review,
        score_platform_response,
    )

    manifest = load_manifest(manifest_path)
    golden_data = json.loads(golden_path.read_text(encoding="utf-8"))
    items = golden_data.get("items") or []
    problems = validate_golden_fixture_pointers(manifest, items)
    if problems:
        print("VALIDATION FAILED:", file=sys.stderr)
        for p in problems:
            print(f"  - {p}", file=sys.stderr)
        return 1

    if item_filter:
        items = [i for i in items if i.get("item_id") == item_filter]
    if lane_filter:
        items = [i for i in items if i.get("lane") == lane_filter]
    if not items:
        print("No items to run", file=sys.stderr)
        return 1

    if execute:
        _configure_golden_execute_env()

    output_dir.mkdir(parents=True, exist_ok=True)
    profile = _eval_profile(str(golden_data.get("schema_version") or "1.0"), manifest_path)
    if execute:
        profile = _enrich_eval_profile_with_timeout(profile)
    (output_dir / "eval_profile.json").write_text(json.dumps(profile, indent=2), encoding="utf-8")

    if not execute:
        summary = {
            "mode": "dry-run",
            "items": len(items),
            "manifest": str(manifest_path),
            "golden": str(golden_path),
            "packs": sorted({i["policy_pack_id"] for i in items}),
        }
        (output_dir / "dry_run_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
        print(json.dumps(summary, indent=2))
        print("Dry-run OK. Use --execute for live staging eval.")
        return 0

    structural_scores = []
    item_outputs: list[dict[str, Any]] = []
    for item in items:
        item_id = item["item_id"]
        print(f"\n=== {item_id} lane={item['lane']} ===")
        pack = resolve_pack(str(item["policy_pack_id"]), manifest)
        try:
            if item.get("execution") == "direct_review" or item["lane"] == "policy_compare":
                review, elapsed = await _run_case2_direct(item, pack)
                tenant = str(item.get("tenant_id") or pack.tenant_id)
                timeout_for_gate = _golden_timeout_for_gate(tenant_id=tenant)
                score = score_direct_review(
                    item,
                    review,
                    contract_text=pack.contract.contract_text,
                    elapsed_s=elapsed,
                    timeout_seconds=timeout_for_gate,
                )
                diag = build_findings_diag(
                    review,
                    contract_text=pack.contract.contract_text,
                    item_id=item_id,
                )
                (output_dir / f"findings_diag_{item_id}.json").write_text(
                    json.dumps(diag, indent=2), encoding="utf-8"
                )
                item_outputs.append(
                    {
                        "item_id": item_id,
                        "elapsed": elapsed,
                        "keys": list(review.keys()),
                        "findings_diag": {
                            "g04_fail_count": diag.get("g04_fail_count"),
                            "g05_fail_count": diag.get("g05_fail_count"),
                            "bucket_counts_on_fails": diag.get("bucket_counts_on_fails"),
                        },
                    }
                )
            else:
                resp, elapsed = await _run_platform_item(item, pack)
                score = score_platform_response(
                    item,
                    response_usable=resp.response_usable,
                    incomplete=resp.incomplete,
                    error_code=resp.error_code,
                    success=resp.success,
                    output_md=resp.output or "",
                    artifacts=resp.artifacts or {},
                    contract_text=pack.contract.contract_text,
                    elapsed_s=elapsed,
                )
                item_outputs.append(
                    {
                        "item_id": item_id,
                        "success": resp.success,
                        "response_usable": resp.response_usable,
                        "mode": (resp.artifacts or {}).get("review_mode"),
                        "elapsed": elapsed,
                    }
                )
            structural_scores.append(score)
            print(f"  evaluable={score.evaluable} pass={score.structural_pass}")
        except Exception as exc:
            print(f"  ERROR: {exc}", file=sys.stderr)
            fail = StructuralScore(item_id=item_id, lane=str(item["lane"]), evaluable=False)
            fail.unevaluable_reasons.append(str(exc)[:200])
            structural_scores.append(fail)

    scorecard = build_structural_scorecard(structural_scores)
    (output_dir / "structural_results.json").write_text(json.dumps(scorecard, indent=2), encoding="utf-8")
    (output_dir / "item_outputs_redacted.json").write_text(json.dumps(item_outputs, indent=2), encoding="utf-8")
    print(f"\nStructural pass rate: {scorecard['structural_pass_rate']}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Phase 6 legal golden eval")
    parser.add_argument("--golden", type=Path, default=REVIEW_ROOT / "tests" / "fixtures" / "legal_golden_v1.json")
    parser.add_argument("--manifest", type=Path, default=REVIEW_ROOT / "tests" / "fixtures" / "legal_golden_manifest.json")
    parser.add_argument("--output-dir", type=Path, default=LEGAL_ROOT / "temp_java_sync" / "outputs" / "legal_golden_latest")
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--item-id", type=str, default=None)
    parser.add_argument("--lane", type=str, default=None)
    args = parser.parse_args()
    if args.execute:
        _load_review_env()
    return asyncio.run(
        run_eval(
            golden_path=args.golden.resolve(),
            manifest_path=args.manifest.resolve(),
            output_dir=args.output_dir.resolve(),
            execute=args.execute,
            item_filter=args.item_id,
            lane_filter=args.lane,
        )
    )


if __name__ == "__main__":
    raise SystemExit(main())
