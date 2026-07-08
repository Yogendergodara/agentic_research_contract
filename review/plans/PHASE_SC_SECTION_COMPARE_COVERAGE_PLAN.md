# Phase SC — Section Compare Coverage Recovery

**ID:** `DR-PHASE-SC`  
**Parent:** [PHASE_RX_POST_VT_RECOVERY_PLAN.md](./PHASE_RX_POST_VT_RECOVERY_PLAN.md)  
**Status:** **IMPLEMENTED**  
**Baseline:** Post-RX smoke — section compare **2.5/10**; SSA 0/8; VSA 6/21 + **11 compare_failed**; final gap verify not re-running 429 failures  
**Target:** Section compare **5–7/10** on VSA; SSA **>0** compared; VSA compare_failed **≤3**

---

## 1. Root causes → solutions

| ID | Root cause | Evidence | SC fix |
|----|------------|----------|--------|
| **SC-1** | `compare_failed` findings have **no policy_quote** → `eligible_for_unclear_recompare` returns False | VSA 11 IPC compare_failed, empty quotes; `unclear_recompared: 2` only | Eligible when `source=section_compare_failed` + `contract_section_id` (hits exist in bundle) |
| **SC-2** | `ipc_fallback` uses **evidence** decisions not **post-obligation** outcomes | SSA 0/8 — evidence says `compare` but obligation output IPC/INCONCLUSIVE | Prefer `obligation_findings` over evidence when present (serial_hybrid) |
| **SC-3** | 429 failures exhausted in-batch; **no deferred serial retry** after cooldown | RX-4 backoff insufficient; 11 compare_failed remain | `compare_deferred_retry_*` — serial pass with 12s stagger, max 8 sections |
| **SC-4** | Parallel batch compare hits quota simultaneously | VSA 5×429 | Deferred retry runs **serial** (concurrency=1) after main batches |
| **SC-5** | Section cutover skips sections with obligation `compare` evidence decision | D2 design — even when obligation LLM only produced IPC | SC-2 fixes via post-obligation finding status |
| **SC-6** | Catalog / coverage gate IPC | Not section compare — out of scope | Policy library (B1) |

---

## 2. Implementation

### SC-1 — `unclear_recompare.py`

`compare_failed` / `rate_limited` + `section_compare_failed` source → eligible with `contract_section_id` only.

### SC-2 — `section_compare_nodes.py`

```python
def _ipc_fallback_section_ids_for_cutover(state, settings):
    if state.get("obligation_findings"):
        return _ipc_fallback_section_ids(state)  # post-obligation outcomes
    ...
```

### SC-3/4 — `compare_failed_recovery.py` + `section_compare_llm.py`

New settings:

| Setting | Default |
|---------|---------|
| `compare_deferred_retry_enabled` | `true` |
| `compare_deferred_retry_delay_seconds` | `12.0` |
| `compare_deferred_retry_max_sections` | `8` |
| `compare_deferred_retry_rate_limited_only` | `true` |

`apply_deferred_compare_failed_retry()` at end of `compare_section_batch`.

---

## 3. Validation

```powershell
cd d:\Ankit_legal\Legal\review\review_agent
python -m pytest tests/test_sc_section_compare_coverage.py tests/test_unclear_recompare.py tests/test_rx_post_vt_recovery.py -q
```

Smoke re-run optional — VSA compare_failed should drop; SSA section compare > 0.
