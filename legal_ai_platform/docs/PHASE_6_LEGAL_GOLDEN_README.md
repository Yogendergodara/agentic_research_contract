# Phase 6 — Legal Golden Eval

**Parent:** [`WAVE_4_PRODUCTION_SAFE_PLAN.md`](../../../../WAVE_4_PRODUCTION_SAFE_PLAN.md) · [`NEXT_IMPLEMENTATION_PLAN.md`](../../../../NEXT_IMPLEMENTATION_PLAN.md) §8

Eval-only Tier 1 harness. Does **not** prove legal accuracy until counsel signs `signed_off_label` (WP5).

## Files

| File | Role |
|------|------|
| `review/review_agent/tests/fixtures/legal_golden_manifest.json` | Pointers to `temp_java_sync/fixtures/` |
| `review/review_agent/tests/fixtures/legal_golden_v1.json` | 30 items, eng `candidate_expectations` only |
| `review/review_agent/review_agent/services/legal_golden_loader.py` | Resolve packs |
| `review/review_agent/review_agent/services/legal_golden_scorer.py` | Structural gates G-01..G-11 |
| `review/review_agent/scripts/run_legal_golden_eval.py` | **Canonical** live/dry-run runner |
| `temp_java_sync/run_legal_golden_eval.py` | Thin wrapper to script above |

## Prerequisites

1. Phases 0–5 committed  
2. Staging env from `REVIEW_LANE_STAGING_ENV.manifest.example`  
3. Document MCP + LLM keys for `--execute`  

## Commands

```bash
# Dry-run (CI-safe)
cd Legal/review/review_agent
python scripts/run_legal_golden_eval.py

# Offline structural tests (CI)
pytest tests/test_legal_golden_scorer.py -q

# Live staging (manual)
python scripts/run_legal_golden_eval.py --execute --output-dir ../../temp_java_sync/outputs/legal_golden_YYYYMMDD

# Single item
python run_legal_golden_eval.py --execute --item-id C2-acme-liability-01
```

## Case 2 path (mandatory)

Uses `sync_pack_policies` → real `policy_document_ids` → `run_direct_case2_review`.  
**Never** uses `four_case_live_battery` random UUID c2 builder.

## Scoring

1. **Structural gates** — automated (`legal_golden_scorer.py`)  
2. **Counsel rubric** — `LEGAL_GOLDEN_COUNSEL_WORKSHEET.md` (human, WP5)  

External claims require `counsel.signed_off_at` on all scored items.

| Overall pass-equivalent | Allowed claim |
|----------------------|---------------|
| ≥0.75 | 7–7.5 sampled assistive legal |
| ≥0.80 | 7–8 sampled assistive legal |

Always: **necessary but not sufficient**.

## VSA (phase7 smoke contract)

Phase 7 ABC_Tech VSA smoke reached `incomplete=N` (Wave 3). **Not in golden v1.0 Case 2 set.**

| Pack | In v1.0? | Notes |
|------|----------|-------|
| `vra_vsa` golden pack | Yes — 4 items (C1/C3/C4) | Separate from phase7 smoke tenant |
| phase7 `ABC_Tech` VSA | No | **WP-GOLDEN-VSA-v1.1** stretch only — after C2 pilot 2/2 + counsel review |
