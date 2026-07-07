import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent / "outputs"
AFTER = ROOT / "phase5_after" / "multi_contract_pcov_summary.json"
BASELINES = {
    "tier3_before": ROOT / "tier3_before",
    "tier2_before": ROOT / "tier2_before",
    "tier1_before": ROOT / "tier1_before",
}

after = {r["case_id"]: r for r in json.loads(AFTER.read_text(encoding="utf-8"))}
print("Phase 5 smoke vs baselines\n")
for name, folder in BASELINES.items():
    p = folder / "multi_contract_pcov_summary.json"
    if not p.exists():
        continue
    before = {r["case_id"]: r for r in json.loads(p.read_text(encoding="utf-8"))}
    print(f"=== {name} ===")
    print(f"{'Case':<14} {'Find':>10} {'NC':>8} {'IPC':>8} {'429':>8} {'Inc':>8}")
    for cid in ("ssa", "vsa", "xecurify_nda", "acme_nda"):
        b = before.get(cid)
        a = after.get(cid)
        if not b or not a:
            continue
        print(
            f"{cid:<14} "
            f"{b.get('findings')}->{a.get('findings'):>4} "
            f"{b.get('nc')}->{a.get('nc'):>4} "
            f"{b.get('ipc')}->{a.get('ipc'):>4} "
            f"{b.get('rate_limits')}->{a.get('rate_limits'):>4} "
            f"{str(b.get('incomplete'))[0]}->{str(a.get('incomplete'))[0]:>4}"
        )
    print()
