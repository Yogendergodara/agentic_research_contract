import json
from pathlib import Path
from collections import Counter

cases = {
    "SSA": "software_support_agreement_vra_smoke.json",
    "VSA": "vendor_services_agreement_vra_smoke.json",
    "Xecurify": "xecurify_nda_pcov_smoke.json",
    "Acme": "acme_nda_pcov_smoke.json",
}


def metrics(folder: str, fname: str) -> dict | None:
    p = Path("outputs") / folder / fname
    if not p.is_file():
        return None
    d = json.loads(p.read_text(encoding="utf-8"))
    findings = d.get("findings") or []
    st = Counter(f.get("status") for f in findings)
    art = d.get("artifact") or {}
    if isinstance(art, str):
        try:
            art = json.loads(art)
        except Exception:
            art = {}
    ed = (art or {}).get("engine_diagnosis") or {}
    rc = ed.get("review_confidence") or {}
    res = ed.get("resilience") or {}
    funnel = (ed.get("obligation_pipeline") or {}).get("funnel") or {}
    return {
        "findings": len(findings),
        "nc": st.get("NON_COMPLIANT", 0),
        "ipc": st.get("INSUFFICIENT_POLICY_CONTEXT", 0),
        "inconclusive": st.get("INCONCLUSIVE", 0),
        "compliant": st.get("COMPLIANT", 0),
        "confident_pct": rc.get("confident_section_pct"),
        "section_ipc_pct": rc.get("ipc_section_pct"),
        "rate_limits": res.get("llm_rate_limit_events", 0),
        "single_retry_batches": funnel.get("single_retry_batches"),
        "single_recovered": funnel.get("single_recovered"),
    }


print("Tier3 (before RC-25) -> RC-25 after")
print(f"{'Contract':<10} {'Find':>12} {'NC':>8} {'IPC':>8} {'Inc':>8} {'429':>6} {'Conf%':>8}")
print("-" * 70)
for label, fname in cases.items():
    b = metrics("tier3_after", fname)
    a = metrics(".", fname)
    if not b or not a:
        print(label, "missing data")
        continue
    print(
        f"{label:<10} "
        f"{b['findings']:>4}->{a['findings']:<4} "
        f"{b['nc']:>2}->{a['nc']:<4} "
        f"{b['ipc']:>2}->{a['ipc']:<4} "
        f"{b['inconclusive']:>2}->{a['inconclusive']:<4} "
        f"{b['rate_limits']:>2}->{a['rate_limits']:<4} "
        f"{str(b.get('confident_pct')):>4}->{str(a.get('confident_pct'))}"
    )
