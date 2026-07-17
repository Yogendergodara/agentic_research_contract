"""Load Phase 6 legal golden manifest and fixture packs."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any


def legal_repo_root() -> Path:
    """Legal/ repo root (parent of review/review_agent)."""
    return Path(__file__).resolve().parents[4]


def default_manifest_path() -> Path:
    return Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "legal_golden_manifest.json"


def default_golden_path() -> Path:
    return Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "legal_golden_v1.json"


@dataclass(frozen=True)
class ResolvedContract:
    contract_id: str
    tenant_id: str
    contract_text: str
    contract_title: str
    contract_type: str


@dataclass(frozen=True)
class ResolvedPack:
    pack_id: str
    tenant_id: str
    contract_id: str
    contract: ResolvedContract
    policy_sync_bodies: list[dict[str, Any]]
    policy_paste_bodies: list[dict[str, str]]


def _fixtures_root(manifest: dict[str, Any], *, repo_root: Path | None = None) -> Path:
    root = repo_root or legal_repo_root()
    rel = str(manifest.get("fixtures_root") or "temp_java_sync/fixtures")
    return (root / rel).resolve()


def _read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def contract_fixture_to_text(contract: dict[str, Any]) -> str:
    sections = contract.get("sections") or []
    if sections:
        return "\n\n".join(
            f"{s.get('section_id', '')} {s.get('title', '')}\n{s.get('text', '')}".strip()
            for s in sections
            if s.get("text")
        )
    return str(contract.get("contract_text") or contract.get("text") or "").strip()


def policy_fixture_to_sync(policy: dict[str, Any]) -> dict[str, Any]:
    sections = policy.get("sections") or []
    if sections:
        text = "\n\n".join(
            f"{s.get('title', '').strip()}\n{s.get('text', '').strip()}".strip()
            for s in sections
            if s.get("text")
        )
    else:
        text = str(policy.get("text") or "").strip()
    return {
        "policy_ref": policy.get("policy_ref"),
        "title": policy.get("title") or policy.get("policy_ref") or "Policy",
        "text": text,
        "policy_type": policy.get("policy_type") or "nda",
    }


def policy_text_file_to_sync(path: Path) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8").strip()
    title = path.stem.replace("_", " ").title()
    first_line = text.splitlines()[0].strip() if text else title
    if first_line and len(first_line) < 120:
        title = first_line
    return {
        "policy_ref": path.stem,
        "title": title,
        "text": text,
        "policy_type": "policy",
    }


def load_manifest(path: Path | None = None) -> dict[str, Any]:
    manifest_path = path or default_manifest_path()
    return _read_json(manifest_path)


def load_golden_items(path: Path | None = None) -> list[dict[str, Any]]:
    golden_path = path or default_golden_path()
    data = _read_json(golden_path)
    items = data.get("items") or data
    if isinstance(items, dict):
        raise ValueError("golden file must contain a list under 'items'")
    return list(items)


def _resolve_contract(pack: dict[str, Any], fixtures_dir: Path) -> ResolvedContract:
    spec = pack["contract"]
    kind = spec["kind"]
    path = fixtures_dir / spec["path"]
    if kind == "json_sections":
        raw = _read_json(path)
        return ResolvedContract(
            contract_id=str(pack.get("contract_id") or ""),
            tenant_id=str(pack.get("tenant_id") or ""),
            contract_text=contract_fixture_to_text(raw),
            contract_title=str(raw.get("title") or "Contract"),
            contract_type=str(raw.get("contract_type") or "nda"),
        )
    if kind == "text":
        text = path.read_text(encoding="utf-8")
        return ResolvedContract(
            contract_id=str(pack.get("contract_id") or ""),
            tenant_id=str(pack.get("tenant_id") or ""),
            contract_text=text,
            contract_title=str(spec.get("title") or "Contract"),
            contract_type=str(spec.get("contract_type") or "nda"),
        )
    if kind == "xecurify_e2e":
        raw = _read_json(path)
        return ResolvedContract(
            contract_id=str(pack.get("contract_id") or ""),
            tenant_id=str(raw.get("tenant_id") or pack.get("tenant_id") or ""),
            contract_text=str(raw.get("contract_text") or "").strip(),
            contract_title="Mutual NDA - Xecurify / Recipient",
            contract_type="nda",
        )
    raise ValueError(f"unsupported contract kind: {kind}")


def _load_policy_sync_bodies(policies_spec: dict[str, Any], fixtures_dir: Path) -> list[dict[str, Any]]:
    kind = policies_spec["kind"]
    if kind == "embedded_in_contract":
        raw = _read_json(fixtures_dir / policies_spec["path"])
        return [policy_fixture_to_sync(p) for p in raw.get("policies") or []]
    bodies: list[dict[str, Any]] = []
    if kind == "json_glob":
        for rel in policies_spec.get("paths") or []:
            bodies.append(policy_fixture_to_sync(_read_json(fixtures_dir / rel)))
        return bodies
    if kind == "text_glob":
        for rel in policies_spec.get("paths") or []:
            bodies.append(policy_text_file_to_sync(fixtures_dir / rel))
        return bodies
    raise ValueError(f"unsupported policies kind: {kind}")


def resolve_pack(
    pack_id: str,
    manifest: dict[str, Any] | None = None,
    *,
    repo_root: Path | None = None,
) -> ResolvedPack:
    manifest = manifest or load_manifest()
    packs = manifest.get("packs") or {}
    if pack_id not in packs:
        raise KeyError(f"unknown policy pack: {pack_id}")
    pack = packs[pack_id]
    fixtures_dir = _fixtures_root(manifest, repo_root=repo_root)
    contract = _resolve_contract(pack, fixtures_dir)
    sync_bodies = _load_policy_sync_bodies(pack["policies"], fixtures_dir)
    paste_bodies = [
        {"title": b["title"], "text": b["text"], "policy_type": b.get("policy_type")}
        for b in sync_bodies
    ]
    return ResolvedPack(
        pack_id=pack_id,
        tenant_id=str(pack.get("tenant_id") or contract.tenant_id),
        contract_id=str(pack.get("contract_id") or contract.contract_id),
        contract=contract,
        policy_sync_bodies=sync_bodies,
        policy_paste_bodies=paste_bodies,
    )


def resolve_all_packs(
    manifest: dict[str, Any] | None = None,
    *,
    repo_root: Path | None = None,
) -> dict[str, ResolvedPack]:
    manifest = manifest or load_manifest()
    return {
        pack_id: resolve_pack(pack_id, manifest, repo_root=repo_root)
        for pack_id in (manifest.get("packs") or {})
    }


def validate_golden_fixture_pointers(
    manifest: dict[str, Any] | None = None,
    items: list[dict[str, Any]] | None = None,
    *,
    repo_root: Path | None = None,
) -> list[str]:
    """Dry-run validation; returns list of problems (empty = ok)."""
    problems: list[str] = []
    manifest = manifest or load_manifest()
    items = items or load_golden_items()
    packs = manifest.get("packs") or {}
    fixtures_dir = _fixtures_root(manifest, repo_root=repo_root)
    if not fixtures_dir.is_dir():
        problems.append(f"fixtures_root missing: {fixtures_dir}")
    for item in items:
        pack_id = item.get("policy_pack_id")
        if pack_id not in packs:
            problems.append(f"{item.get('item_id')}: unknown pack {pack_id}")
            continue
        try:
            resolve_pack(str(pack_id), manifest, repo_root=repo_root)
        except Exception as exc:
            problems.append(f"{item.get('item_id')}: pack resolve failed: {exc}")
    lane_counts: dict[str, int] = {}
    for item in items:
        lane = str(item.get("lane") or "")
        lane_counts[lane] = lane_counts.get(lane, 0) + 1
        if lane == "policy_compare" and item.get("contract_id") == "vra_vsa":
            problems.append(f"{item.get('item_id')}: VSA excluded from Case 2 v1")
    expected = {
        "contract_qa": 8,
        "policy_compare": 10,
        "scoped_check": 8,
        "adhoc_test": 4,
    }
    for lane, count in expected.items():
        if lane_counts.get(lane, 0) != count:
            problems.append(f"lane {lane}: expected {count}, got {lane_counts.get(lane, 0)}")
    return problems
