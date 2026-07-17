# Phase IPC5 — Dynamic Recovery Plan (root cause → solution)

**Parent:** [PHASE_IPC4_ROUTING_OR_SKIP_RECOVERY_PLAN.md](./PHASE_IPC4_ROUTING_OR_SKIP_RECOVERY_PLAN.md) · [PHASE_PR01_PRECISION_FUNNEL_RECOVERY_PLAN.md](./PHASE_PR01_PRECISION_FUNNEL_RECOVERY_PLAN.md)  
**Status:** **IMPLEMENTED** (IPC5-D1..D4)  
**Baseline:** Atlassian smoke run4/run5 — obligation IPC 0.78–0.97; run5 taxonomy fix cleared `routing_or_skip` but 429 inflated IPC

---

## 1. Problem matrix (root cause → dynamic solution)

| Bucket | Root cause | Why deterministic-only fails | IPC5 solution | Flag |
|--------|------------|------------------------------|---------------|------|
| **`routing_or_skip`** | Empty fenced catalog (`topics[]` empty on Atlassian) | Semantic search + title overlap miss | IPC4 taxonomy recovery → expand → retrieve (done) | `catalog_match_taxonomy_recovery_enabled` |
| **`insufficient_evidence`** | Hits exist but lexical overlap &lt; 0.15 after expand | Paraphrase ≠ token overlap | **E-EV1** embedding cosine gate defers to compare | `evidence_semantic_overlap_enabled` |
| **`low_routing_confidence`** | Planner conf &lt; 0.60 after expand exhausted | Strong rerank ignored when global rerank bypass off | **IPC5-D1** marginal retrieval defer in low-conf branch only | `evidence_low_routing_rerank_defer_enabled` |
| **`low_concept_overlap`** | Lexical Jaccard miss, rerank strong | Same paraphrase gap | Semantic overlap + PR-01 rerank bypass + catalog-strong defer | PR-01 + E-EV1 |
| **Inflated IPC % (0.95+)** | 429 / compare failures count as IPC; few compares complete | Not a routing bug | Rate-limit cooldown; `LLM_GLOBAL_CONCURRENCY=2`; batch sizes tuned | env Tier-1 |
| **Unstable obligation count** | LLM extract non-determinism + cap order | IPC % noisy across runs | **IPC5-D3** stable section/obligation ordering; temp=0 | `COMPLIANCE_LLM_TEMPERATURE=0` |
| **Silent catalog cap** | `max_catalog_search_calls_per_review` truncates queries | Late obligations get empty catalog → false `routing_or_skip` | **IPC5-D2** cap-hit telemetry in `compliance_stats` | observability |
| **Section `coverage_gate_ipc`** | Off-topic retrieval hits | Obligation path fix does not help | Section retrieval + `FINAL_VERIFY_COVERAGE_GATE_RECOMPARE` (existing) | separate track |
| **Section `no_policy`** | Zero policy hits for section | Boilerplate vs substantive | `section_gap_status` (existing); E-BP2 optional | `ipc3_boilerplate_substantive_override_enabled` |

---

## 2. Design principle (dynamic over blind IPC)

```text
Deterministic gates (lexical, score floors)  →  fast filter
Embedding semantic overlap (E-EV1)         →  paraphrase recall
Catalog-strong + marginal rerank defer       →  queue compare LLM
Compare LLM                                  →  final precision (IPC / NC / INCONCLUSIVE)
```

**Rule:** Pre-compare `ipc_item_from_evidence()` is reserved for **clear misses** (no candidates, no hits, boilerplate skip). Marginal rows with retrieval signal → **compare queue**.

---

## 3. Implementations (IPC5)

### IPC5-D1 — Wire `evidence_low_routing_rerank_defer` (was dead code)

**Root cause:** `_low_routing_rerank_defer_passes()` defined but never called; duplicated `_rerank_bypass_passes` which requires global `evidence_rerank_bypass_enabled`.

**Fix:**
- Add `_marginal_retrieval_defer_passes()` — strong rerank + half lexical floor **without** requiring global rerank bypass.
- Call `_low_routing_rerank_defer_passes()` in `evaluate_evidence_sufficiency()` before emitting `low_routing_confidence` IPC.
- Enables strict global rerank-off deployments to still defer marginal rows in the low-confidence branch.

**Files:** `evidence_sufficiency.py`, `test_evidence_sufficiency.py`

### IPC5-D2 — Catalog search cap observability

**Root cause:** When `catalog_search_calls >= max`, query loop breaks silently → empty fenced set mistaken for true no-policy gap.

**Fix:**
- `routing_limits.py`: `catalog_search_cap_hit` ContextVar.
- `catalog_matcher.py`: set flag when cap truncates queries.
- `routing_nodes.py`: expose `routing_catalog_search_cap_hit` in `compliance_stats`.

### IPC5-D3 — Extract stability

**Root cause:** Section batch boundaries depend on input order; cap round-robin drops differ when obligation order varies.

**Fix:**
- Sort sections by `section_id` before batching in `extract_obligations_batch`.
- Sort obligations by `obligation_id` before return.

### IPC5-D4 — Enable dynamic gates (env)

For Atlassian / `parallel_hybrid` smokes:

```env
EVIDENCE_SEMANTIC_OVERLAP_ENABLED=true
EVIDENCE_MIN_SEMANTIC_OVERLAP=0.72
EVIDENCE_LOW_ROUTING_RERANK_DEFER_ENABLED=true
EVIDENCE_CATALOG_STRONG_DEFER_ENABLED=true   # default on
CATALOG_MATCH_TAXONOMY_RECOVERY_ENABLED=true # default on
```

Enable **one new flag per smoke** when measuring bucket movement; IPC5 ships D1–D3 code + env recommendations.

---

## 4. Funnel after IPC5

```text
Obligation → Extract (stable order, temp=0)
         → Planner → Catalog (+ taxonomy recovery if empty)
         → Retrieve → Evidence gates
              ├ lexical overlap pass → compare
              ├ semantic overlap pass (E-EV1) → compare
              ├ catalog-strong defer (IPC4) → compare
              ├ marginal rerank defer (IPC5-D1) → compare
              ├ expand (insufficient_evidence)
              └ clear miss → IPC
         → Compare LLM (arbiter)
```

---

## 5. Rollout & validation

| Step | Action | Success metric |
|------|--------|----------------|
| 1 | pytest `test_evidence_sufficiency` + `test_catalog_matcher` | green |
| 2 | Mistral smoke after 429 cooldown → `run8.json` | `routing_or_skip=0`, compares ≫ 2 |
| 3 | Compare buckets vs run4 | `insufficient_evidence` ↓, `low_routing_confidence` ↓ |
| 4 | Check `routing_catalog_search_cap_hit` | false on Atlassian (150 cap sufficient) |
| 5 | Re-run extract twice | `obligation_count` variance band &lt; 10% |

**Do not** interpret IPC % until `obligation_compare_count / obligation_compare_queued` ≥ 0.8 (no 429 massacre).

---

## 6. Out of scope (future IPC6)

- Micro-LLM evidence defer gate (`evidence_llm_defer_enabled`)
- Section-path `no_policy` retrieval widening
- OB-02B policy `topics[]` re-index (fixes catalog at source)
- Paid Gemini / higher TPM provider for full smokes
