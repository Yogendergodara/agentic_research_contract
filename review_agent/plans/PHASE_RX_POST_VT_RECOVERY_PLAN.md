# Phase RX — Post-VT Recovery (Compare Funnel + 429 + Routing IPC)

**ID:** `DR-PHASE-RX`  
**Parent:** [PHASE_VERDICT_TRUST_PLAN.md](./PHASE_VERDICT_TRUST_PLAN.md) · [PHASE_POLICY_COVERAGE_PLAN.md](./PHASE_POLICY_COVERAGE_PLAN.md)  
**Status:** **IMPLEMENTED**  
**Baseline:** Multi-contract smoke post-VT (SSA/VSA/Xecurify/Acme) — 0 ungrounded COMPLIANT; section compare 0–29%; obligation compare NameError on all runs  
**Scope:** Production-safe funnel recovery — no graph rewrite, bounded LLM retries, preserve operational gap honesty

---

## 1. Smoke-test root causes (ordered)

| ID | Symptom | Root cause | RX fix |
|----|---------|------------|--------|
| **RX-1** | `obligation_compare_failed` all contracts | `validate_obligation_compare_items` not imported in `obligation_compare_nodes.py` | **Import** (shipped) |
| **RX-2** | SSA 0/8 section compare; all INCONCLUSIVE | `ipc_fallback` cutover skips sections when obligations exist; obligation compare failed → no findings | **Fallback:** when `obligation_compare_failed`, run section compare on all sections (serial_hybrid) |
| **RX-3** | VSA 12× `low_routing_confidence` evidence skip | `evidence_low_routing_rerank_defer_enabled=false` — strong retrieval still IPC on low planner confidence | **Default on** — defer to compare LLM when hits + catalog candidates strong |
| **RX-4** | VSA 11× `compare_failed`, 5× 429 | Batch single-retry fires immediately; no cooldown between rate-limited section retries | **Rate-limit backoff** on section compare single-retry path |
| **RX-5** | Coverage backfill lost in arbitration | `arbitrate_findings` merges same-section operational gaps with compare findings | **Skip arbitration** for `coverage_backfill` / `compare_failed` gap rows |
| **RX-6** | Guard 0 checked on VSA/Xecurify | `guard_pass_non_compliant_only=true` skips grounded COMPLIANT | **`guard_pass_grounded_compliant_enabled`** — spot-check grounded COMPLIANT rationales |
| **RX-7** | High IPC (catalog gaps) | Missing org policies (BCP, legal notices, subcontracting) | **Report/catalog recs** (PCOV shipped); policy library content — out of code scope |
| **RX-8** | REVIEW INCOMPLETE | Low compare coverage + 429 | RX-2/3/4 reduce; full sign-off needs policy library + quota headroom |

---

## 2. Implementation detail

### RX-1 — Obligation compare import (P0)

```python
from review_agent.services.routing_validation import validate_obligation_compare_items
```

**File:** `graph/obligation_compare_nodes.py`

### RX-2 — Obligation-fail section path recovery (P0)

In `_sections_for_legacy_compare`: if `compliance_stats.obligation_compare_failed`, return **all** review sections (ignore cutover skip). Safe in `serial_hybrid` where obligation_compare runs before section_compare_llm.

**File:** `graph/section_compare_nodes.py`

### RX-3 — Low routing rerank defer (P1)

```python
evidence_low_routing_rerank_defer_enabled: bool = True  # was False
```

**File:** `config.py` — uses existing `_low_routing_rerank_defer_passes` in `evidence_sufficiency.py`

### RX-4 — Section compare 429 backoff (P1)

New settings:

| Setting | Default |
|---------|---------|
| `compare_rate_limit_retry_enabled` | `true` |
| `compare_rate_limit_retry_delay_seconds` | `8.0` |
| `compare_rate_limit_retry_max_per_section` | `1` |

On single-section retry in `section_compare_llm.py`: if `is_rate_limited(exc)`, sleep + retry once before emitting `_failure_items`.

### RX-5 — Arbitration preserves operational gaps (P1)

`_findings_should_arbitrate` returns `False` if either finding has `gap_type` in `{coverage_backfill, compare_failed}`.

**File:** `services/finding_dedupe.py`

### RX-6 — Guard grounded COMPLIANT (P2)

```python
guard_pass_grounded_compliant_enabled: bool = True
```

`_should_guard`: when COMPLIANT + `grounded=true` + quotes + rationale → eligible for guard batch.

**File:** `config.py`, `services/guard_pass.py`

---

## 3. Out of scope (deferred)

- **F1** Full deferred compare queue across final_gap_verify (separate phase)
- **B2** Policy blob sectioning for catalog gaps
- **K1** Dimension label quality
- Parallel-hybrid obligation-fail fallback (merge-time re-compare)

---

## 4. Validation

```powershell
cd d:\Ankit_legal\Legal\review\review_agent
python -m pytest tests/test_rx_post_vt_recovery.py tests/test_finding_dedupe.py tests/test_guard_pass.py tests/test_evidence_sufficiency.py tests/test_rg1_ob1.py -q
```

**Re-run smoke (optional):**

```powershell
cd d:\Ankit_legal\Legal\temp_java_sync
python run_multi_contract_smoke.py
```

**Pass criteria:**

| Metric | Target |
|--------|--------|
| `obligation_compare_failed` | `false` on all contracts |
| `compliant_ungrounded` | 0 |
| SSA section compare | > 0 compared |
| VSA `low_routing_confidence` skips | reduced vs 12 |
| VSA 429 compare_failed | reduced with backoff |
