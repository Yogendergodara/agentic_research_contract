import json
from pathlib import Path
from collections import Counter

cases = {
    'ssa': 'software_support_agreement_vra_smoke.json',
    'vsa': 'vendor_services_agreement_vra_smoke.json',
    'xecurify_nda': 'xecurify_nda_pcov_smoke.json',
    'acme_nda': 'acme_nda_pcov_smoke.json',
}

checkpoints = [
    ('BASELINE (pre-Tier1)', 'tier1_before'),
    ('AFTER TIER 1', 'tier2_before'),
    ('AFTER TIER 2', 'tier3_before'),
    ('AFTER TIER 3', '.'),
]

def metrics(path):
    d = json.loads(path.read_text(encoding='utf-8'))
    findings = d.get('findings') or []
    st = Counter(f.get('status') for f in findings)
    return {
        'findings': len(findings),
        'nc': st.get('NON_COMPLIANT', 0),
        'ipc': st.get('INSUFFICIENT_POLICY_CONTEXT', 0),
        'inconclusive': st.get('INCONCLUSIVE', 0),
        'compliant': st.get('COMPLIANT', 0),
    }

for key, fname in cases.items():
    print(f"\n=== {key} ===")
    print(f"{'metric':<12} | " + " | ".join(f"{label:>20}" for label, _ in checkpoints))
    print('-' * 90)
    rows = {}
    for label, folder in checkpoints:
        p = Path('outputs') / folder / fname
        if p.is_file():
            rows[label] = metrics(p)
        else:
            rows[label] = {m: None for m in ['findings', 'nc', 'ipc', 'inconclusive', 'compliant']}
    for m in ['findings', 'nc', 'ipc', 'inconclusive', 'compliant']:
        vals = [str(rows[label][m]) for label, _ in checkpoints]
        print(f"{m:<12} | " + " | ".join(f"{v:>20}" for v in vals))
