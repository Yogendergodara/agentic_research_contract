import json
from pathlib import Path
from collections import Counter

ROOT = Path(__file__).resolve().parent / "outputs"
cases = {
    "SSA": "software_support_agreement_vra_smoke.json",
    "VSA": "vendor_services_agreement_vra_smoke.json",
    "Xecurify": "xecurify_nda_pcov_smoke.json",
    "Acme": "acme_nda_pcov_smoke.json",
}


def metrics(folder: str, fname: str) -> dict | None:
    p = ROOT / folder / fname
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
    stats = (art or {}).get("compliance_stats") or d.get("compliance_stats") or {}
    incomplete = "**REVIEW INCOMPLETE:**" in (d.get("summary_markdown") or "")
    return {
        "findings": len(findings),
        "nc": st.get("NON_COMPLIANT", 0),
        "ipc": st.get("INSUFFICIENT_POLICY_CONTEXT", 0),
        "inconclusive": st.get("INCONCLUSIVE", 0),
        "rate_limits": int(res.get("llm_rate_limit_events", stats.get("llm_rate_limit_events", 0)) or 0),
        "confident_pct": rc.get("confident_section_pct"),
        "incomplete": incomplete,
        "degraded": int(stats.get("obligation_compare_degraded", 0) or 0),
    }


def score_run(folder: str) -> tuple[float, float]:
    """Return (overall_score, trust_score) out of 10."""
    rows = [metrics(folder, f) for f in cases.values()]
    rows = [r for r in rows if r]
    if not rows:
        return 0.0, 0.0
    total_find = sum(r["findings"] for r in rows)
    total_ipc = sum(r["ipc"] for r in rows)
    total_nc = sum(r["nc"] for r in rows)
    total_429 = sum(r["rate_limits"] for r in rows)
    incomplete_n = sum(1 for r in rows if r["incomplete"])
    confs = [r["confident_pct"] for r in rows if r["confident_pct"] is not None]
    avg_conf = sum(confs) / len(confs) if confs else 50.0

    # Overall: coverage + fewer incomplete + reasonable IPC
    ipc_ratio = total_ipc / max(total_find, 1)
    overall = 10.0
    overall -= incomplete_n * 0.4
    overall -= min(total_429, 10) * 0.15
    overall -= max(0, ipc_ratio - 0.45) * 4
    overall += min(total_nc, 8) * 0.05  # some NC findings = active review
    overall = max(1.0, min(10.0, overall))

    # Trust: confidence + stability signals
    trust = 10.0
    trust -= incomplete_n * 0.5
    trust -= min(total_429, 10) * 0.2
    trust -= max(0, 70 - avg_conf) * 0.04
    trust -= max(0, ipc_ratio - 0.5) * 3
    trust = max(1.0, min(10.0, trust))
    return round(overall, 1), round(trust, 1)


for baseline in ("tier3_before", "tier2_before"):
    print(f"=== {baseline} -> phase5_after ===")
    for label, fname in cases.items():
        b = metrics(baseline, fname)
        a = metrics("phase5_after", fname)
        if not b or not a:
            print(f"{label}: missing")
            continue
        print(
            f"{label}: find {b['findings']}->{a['findings']} "
            f"nc {b['nc']}->{a['nc']} ipc {b['ipc']}->{a['ipc']} "
            f"429 {b['rate_limits']}->{a['rate_limits']} "
            f"inc {b['incomplete']}->{a['incomplete']}"
        )
    bo, bt = score_run(baseline)
    ao, at = score_run("phase5_after")
    print(f"Score overall: {bo}/10 -> {ao}/10 | trust: {bt}/10 -> {at}/10")
    print()
