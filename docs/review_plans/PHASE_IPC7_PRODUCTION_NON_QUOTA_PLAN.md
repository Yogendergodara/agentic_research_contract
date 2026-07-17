# Phase IPC7 — Production Recovery (excluding rate limits)

**Parent:** [PHASE_IPC6_NON429_RECOVERY_PLAN.md](./PHASE_IPC6_NON429_RECOVERY_PLAN.md)  
**Status:** **IMPLEMENTED** (IPC7-EX1, IPC7-MCP1, IPC7-OBS1)  
**Scope:** All remaining production gaps **except** Mistral 429 / LLM quota

---

## 1. Problem → root cause → fix

| ID | Problem | Root cause | Fix |
|----|---------|------------|-----|
| **EX1** | Obligation count 41–87 across runs | LLM batch JSON **omits entire sections**; code only iterates `result.sections` — missing sections get **zero** obligations | **Section backfill** — 1 fallback obligation per reviewable section with no extract |
| **EX2** | Partial batch drops | Same, within-batch omission | Backfill inside `_extract_sections_batch` for batch members not in LLM response |
| **EX3** | No observability on extract floor | Stats lacked expected vs covered section counts | `extract_sections_expected`, `extract_sections_covered`, `extract_section_backfill_count` |
| **MCP1** | MCP circuit breaker OPEN (run10) | Hardcoded threshold **5**; `parallel_hybrid` retrieval bursts trip breaker on contention/timeouts | Configurable `mcp_circuit_breaker_failure_threshold` default **10** |
| **OBS1** | `mistral_rate_limit_*` missing in artifact | Only `llm_rate_limit_events` copied in `report_node` | Merge full limiter stats in `enrich_compliance_stats_with_posture` |

### Out of scope (this phase)

| ID | Problem | Why deferred |
|----|---------|--------------|
| SC1 | Section `coverage_gate_ipc` ~6 | Section path; needs retrieval/coverage experiment |
| DATA1 | Empty policy `topics[]` | OB-02B re-index (data pipeline) |
| BP1 | Boilerplate 13–20 skips | By design unless E-BP2 |
| RL1 | Mistral 429 | Explicitly excluded |

---

## 2. EX1 design — section coverage floor

```text
filter_review_sections → sorted sections (N)
    → LLM batch extract
    → backfill: ∀ section ∈ sections without obligation → _fallback_obligations()
    → sort by obligation_id
    → cap (unchanged)
```

**Guarantee:** `obligation_count ≥ extract_sections_covered ≥ min(N, cap)`  
**Does not:** Force multi-obligation LLM splits — only ensures **no silent section drop**.

Config (default **on**):

```
OBLIGATION_EXTRACT_BACKFILL_MISSING_SECTIONS=true
```

---

## 3. MCP1 design

```python
mcp_circuit_breaker_failure_threshold: int = 10  # was hardcoded 5
mcp_circuit_breaker_reset_seconds: float = 60.0
```

Lazy-init MCP breaker from settings on first `get_mcp_breaker()`.

---

## 4. Validation

| Test | Asserts |
|------|---------|
| `test_extract_backfill_missing_sections` | LLM returns 1 of 2 sections → backfill adds second |
| `test_extract_section_coverage_stats` | expected/covered/backfill counts |
| `test_mcp_breaker_threshold_from_settings` | threshold=10 requires 10 failures |
| Existing obligation + circuit tests | green |

---

## 5. Expected smoke impact (run11+, quota permitting)

| Metric | Run 10 | Target |
|--------|--------|--------|
| `obligation_count` | 41 | **≥27** (section floor) |
| `extract_section_backfill_count` | — | visible if LLM omits sections |
| MCP breaker OPEN in log | yes | **no** under normal load |
| `insufficient_evidence` | 1 | ≤2 (IPC6 held) |
