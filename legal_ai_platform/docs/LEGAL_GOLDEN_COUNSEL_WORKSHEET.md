# Legal Golden — Counsel Worksheet (Phase 6 WP5)

**Parent:** [`PHASE_6_LEGAL_GOLDEN_README.md`](PHASE_6_LEGAL_GOLDEN_README.md)

Review only items that **pass structural gates** (`structural_pass=true` in `structural_results.json`).

## Per item

| Field | Value |
|-------|-------|
| item_id | |
| lane | |
| structural_pass | yes / no |
| **item_verdict** | pass / partial / fail |

### Case 2 / 4 — per finding

| Dimension | Verdict | Notes |
|-----------|---------|-------|
| Verdict (status) | pass / partial / fail | |
| Quote selection | pass / partial / fail | |
| Rationale | pass / partial / fail | |
| Severity | pass / partial / fail | |
| False positive | pass / partial / fail | |

### Case 1

| Check | pass / partial / fail |
|-------|----------------------|
| Quote answers question | |
| Quote grounded in contract | |

### Case 3

| Check | pass / partial / fail |
|-------|----------------------|
| Verdict matches playbook | |
| scope_note adequate | |

## Sign-off

| Field | Value |
|-------|-------|
| reviewer | |
| date | |
| golden schema_version | 1.0 |
| eval_profile run_at | |

After sign-off: copy `candidate_expectations` → `signed_off_label` in `legal_golden_v1.json` and set `counsel.signed_off_at`.

**Do not** publish external legal quality claims until this worksheet is complete.

## Score bands

- pass + 0.5×partial over evaluable items  
- ≥0.75 → “7–7.5 sampled”  
- ≥0.80 → “7–8 sampled”  
