# Phase IPC6 — Non-429 Recovery Plan

**Parent:** [PHASE_IPC5_DYNAMIC_RECOVERY_PLAN.md](./PHASE_IPC5_DYNAMIC_RECOVERY_PLAN.md)  
**Status:** **IMPLEMENTED** (IPC6-C1, C2, EV1, RL1)  
**Baseline:** Runs 8–9 — `routing_or_skip=0`, catalog cap hit, `insufficient_evidence=5`, `low_relevance_score=1–3`

---

## 1. Remaining problems (excluding 429)

| ID | Symptom | Root cause | IPC6 fix |
|----|---------|------------|----------|
| **C1** | `routing_catalog_search_cap_hit` at 150 | 66–72 obligations × 4 queries ≈ 288; tail obligations get **zero** semantic catalog queries | Raise cap to **300**; count **truncated obligations** |
| **EV1** | `insufficient_evidence` + `low_relevance_score` (~6–8) | Expand exhausted; hits marginal but gates fail; **no compare LLM** | **Expand-exhausted marginal defer** → compare queue |
| **RL1** | Limiter under-paces (2 HTTP/invoke) | `acquire_slot()` once per `invoke_structured`; `_invoke_once` sends 2–3 HTTP calls | **Per-HTTP acquire** inside `_invoke_once` |
| **BP1** | `boilerplate` 17–20 | By design | No change (E-BP2 optional) |
| **SC1** | `coverage_gate_ipc` ~6 sections | Section retrieval off-topic vs `policy_coverage_min_score` | Out of scope (section path) |
| **EX1** | Obligation count 66↔72 | LLM extract variance | IPC5 stable sort (done); monitor |

---

## 2. Implementations

### IPC6-C1 — Catalog search budget

- `max_catalog_search_calls_per_review`: 150 → **300** (covers 72 × 4 = 288)
- `routing_limits.catalog_search_cap_truncated_obligations` — incremented when cap truncates an obligation's query loop
- Exposed in `compliance_stats.routing_catalog_search_cap_truncated_obligations`

### IPC6-EV1 — Expand-exhausted marginal defer

When `expand_round >= evidence_expand_max_rounds`, fenced candidates exist, `hit_count >= 1`, and `max_score >= evidence_min_score × 0.85`:

→ `decision=compare` (compare LLM arbitrates; not blind IPC)

Config (default **on**):

```
evidence_expand_exhausted_defer_enabled=true
evidence_expand_exhausted_min_score_ratio=0.85
```

### IPC6-RL1 — Per-HTTP Mistral pacing

- New `_ainvoke_with_rate_slot(model, messages)` — calls `acquire_slot()` before **each** `ainvoke`
- Remove single acquire from `invoke_structured` outer loop (avoid double-count on first call only)
- Merge `mistral_rate_limit_*` stats into `compliance_stats` via `get_llm_limiter_stats()`

---

## 3. Expected impact (runs 10+)

| Metric | Run 8–9 | Target |
|--------|---------|--------|
| `routing_catalog_search_cap_hit` | true | **false** |
| `insufficient_evidence` | 5 | **≤2** |
| `low_relevance_score` | 1–3 | **≤1** |
| `compare_queued` | 41–46 | **+3–6** (marginal defer) |
| `routing_or_skip` | 0 | 0 (unchanged) |

---

## 4. Validation

1. `pytest` — evidence sufficiency + catalog matcher + llm_gateway
2. Smoke run10 after Mistral cooldown — compare buckets vs run9

---

## 5. Out of scope

- Section `coverage_gate_ipc` (SC1)
- Boilerplate override (BP1)
- OB-02B policy `topics[]` re-index
