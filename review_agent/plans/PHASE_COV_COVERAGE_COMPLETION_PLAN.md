# Phase COV — Coverage Completion (Section Compare + IPC + 429)

**ID:** `DR-PHASE-COV`  
**Parents:** [PHASE_SC_SECTION_COMPARE_COVERAGE_PLAN.md](./PHASE_SC_SECTION_COMPARE_COVERAGE_PLAN.md) · [PHASE_RX_POST_VT_RECOVERY_PLAN.md](./PHASE_RX_POST_VT_RECOVERY_PLAN.md) · [PHASE_VERDICT_TRUST_PLAN.md](./PHASE_VERDICT_TRUST_PLAN.md)  
**Status:** **IMPLEMENTED**  
**Baseline:** VSA post-SC 11/21 (52%); SSA 0/8; Xecurify 3/28; Acme 1/10  

---

## 1. Consolidated root causes (all remaining)

### P0 — Section compare coverage

| ID | Root cause | Evidence |
|----|------------|----------|
| **COV-1** | Sections with obligations but **no obligation_findings** never enter `ipc_fallback` → section compare skipped | SSA 0/8; `section_obligation_skipped=8` |
| **COV-2** | `compare_failed` recompare **capped** too low in final gap verify | VSA: 11 eligible → 1 `unclear_recompared` pre-SC |
| **COV-3** | 429 deferred retry **fixed delay**, stats not in `compliance_stats` | 2 compare_failed remain on VSA |
| **D2** | Cutover skips sections when obligation evidence says `compare` but LLM output IPC-only | Xecurify/Acme low section % |

### P1 — IPC honesty & routing

| ID | Root cause | Evidence |
|----|------------|----------|
| **COV-4** | **Generic IPC** — catalog gap vs routing skip vs retrieval weak not labeled | `clause_type: null`; same IPC status for all |
| **COV-5** | **Confidence** on IPC/INCONCLUSIVE ignores routing uncertainty | 0.98 with routing 0.1 (partially fixed for verdicts) |
| **C2** | `low_routing_confidence` evidence skip (12 VSA) | `obligation_evidence_skip_by_reason` |
| **B1** | Policy library gaps | VSA IPC 21 — BCP, notices, subcontracting |
| **E1** | Mistral quota bursts | VSA 7×429 |

### P2 — ops / deferred

| ID | Root cause | Out of code scope |
|----|------------|-------------------|
| **J1** | Arbitration removes 20–41 findings | By design |
| **I3** | Guard skips IPC/INCONCLUSIVE | Future phase |
| **B2** | Policy blob sectioning | Deferred |
| **L1** | Quota headroom / API tier | Ops |

---

## 2. Solutions (production-safe)

### COV-1 — Silent obligation sections → ipc_fallback

Sections with `obligations` but **zero** `obligation_findings` → treat as `ipc_fallback` (obligation path produced nothing).

**File:** `graph/section_compare_nodes.py` — `_ipc_fallback_section_ids_for_cutover`

### COV-2 — Boost unclear recompare cap for compare_failed

When `compare_failed` findings exist, `effective_unclear_recompare_max_sections` uses `max(scaled, compare_failed_count + 2)`.

**Files:** `config_advisory.py`, `final_verify_llm.py`

### COV-3 — Exponential deferred retry + stats aggregation

- `compare_deferred_retry_backoff_multiplier` (default 1.5)
- Merge `compare_deferred_retry_*` into `compliance_stats` via `extra_stats` on batch

**Files:** `config.py`, `compare_failed_recovery.py`, `section_compare_llm.py`

### COV-4 — IPC reason classification

`classify_ipc_reason_class()` → `catalog_gap` | `routing_skip` | `retrieval_weak` | `boilerplate` | `compare_failed`

Set `metadata.ipc_reason_class` + `review_outcome` on obligation IPC and section IPC findings.

**Files:** `ipc_classification.py`, `obligation_merge.py`, `section_merge.py`

### COV-5 — IPC/INCONCLUSIVE confidence calibration

Cap confidence by routing confidence; extra cap for `low_routing_confidence` / `routing_or_skip`.

**File:** `verdict_trust.py` — `calibrate_finding_confidence`

---

## 3. Expected impact

| Contract | Section compare (target) |
|----------|--------------------------|
| SSA | **2–6/8** (silent-section recovery) |
| VSA | **12–15/21** (recompare cap + defer) |
| Xecurify | **5–8/28** |
| Acme | **2–4/10** |

---

## 4. Validation

```powershell
cd d:\Ankit_legal\Legal\review\review_agent
python -m pytest tests/test_cov_coverage.py tests/test_sc_section_compare_coverage.py -q
```

Full smoke: `python run_multi_contract_smoke.py`
