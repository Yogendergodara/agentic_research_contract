import json
from pathlib import Path

cases = {
    'SSA': 'software_support_agreement_vra_smoke.json',
    'VSA': 'vendor_services_agreement_vra_smoke.json',
    'Xecurify': 'xecurify_nda_pcov_smoke.json',
    'Acme': 'acme_nda_pcov_smoke.json',
}

def load(folder, fname):
    p = Path('outputs') / folder / fname
    if not p.is_file():
        return None
    d = json.loads(p.read_text(encoding='utf-8'))
    art = d.get('artifact')
    if isinstance(art, str):
        try:
            art = json.loads(art)
        except Exception:
            art = {}
    ed = (art or {}).get('engine_diagnosis') or {}
    ops = (art or {}).get('ops') or {}
    return {**ed, '_ops': ops}

def g(d, *path, default=None):
    cur = d
    for p in path:
        if not isinstance(cur, dict):
            return default
        cur = cur.get(p)
    return cur if cur is not None else default

rows = []
for label, fname in cases.items():
    before = load('tier3_before', fname)
    after = load('.', fname)
    if before is None or after is None:
        continue
    rows.append((label, before, after))

print(f"{'Metric':<38} | {'Case':<10} | {'Tier2 (before)':>15} | {'Tier3 (after)':>15}")
print('-' * 90)

metrics = [
    ("Section confident %", ('review_confidence', 'confident_section_pct')),
    ("Section inconclusive %", ('review_confidence', 'inconclusive_section_pct')),
    ("Section IPC %", ('review_confidence', 'ipc_section_pct')),
    ("Obligation IPC rate", ('ipc_summary', 'obligation_ipc_rate')),
    ("Obligation compare rate", ('obligation_pipeline', 'routing_summary', 'compare_rate')),
    ("Routing skip: low_routing_confidence", ('ipc_summary', 'skip_by_reason', 'low_routing_confidence')),
    ("Routing skip: evidence_sufficient", ('ipc_summary', 'skip_by_reason', 'evidence_sufficient')),
    ("Routing skip: low_concept_overlap", ('ipc_summary', 'skip_by_reason', 'low_concept_overlap')),
    ("Section compare items", ('section_pipeline', 'compare_items')),
    ("Section avg hits/section", ('section_pipeline', 'compare_hit_selection', 'avg_hits_per_section')),
    ("Section category-aligned count", ('section_pipeline', 'compare_hit_selection', 'category_aligned_sections')),
    ("Section fallback-primary count", ('section_pipeline', 'compare_hit_selection', 'fallback_primary_sections')),
    ("Section compare batches failed", ('infrastructure', 'section_compare_batches', 'failed')),
    ("Downgrade: quote validate", ('review_confidence', 'downgrade_quote_validate')),
    ("Downgrade: grounding", ('review_confidence', 'downgrade_grounding')),
    ("Ungrounded findings", None),  # from ops, handled separately
    ("LLM rate-limit events", ('resilience', 'llm_rate_limit_events')),
    ("LLM batches failed", ('resilience', 'llm_batches_failed')),
    ("Breaker open events (LLM)", ('resilience', 'breaker_open_events_llm')),
    ("Breaker open events (MCP)", ('resilience', 'breaker_open_events_mcp')),
    ("LLM review posture", ('resilience', 'llm_review_posture')),
    ("MCP cache hit rate", ('infrastructure', 'mcp_cache', 'hit_rate')),
]

for label, before, after in rows:
    print(f"\n=== {label} ===")
    for name, path in metrics:
        if path is None:
            bv = g(before, '_ops', default={}).get('ungrounded_count')
            av = g(after, '_ops', default={}).get('ungrounded_count')
        else:
            bv = g(before, *path)
            av = g(after, *path)
        if bv is None and av is None:
            continue
        print(f"{name:<38} | {'':<10} | {str(bv):>15} | {str(av):>15}")
