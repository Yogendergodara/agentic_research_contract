# Phase 7 — Trust Recovery (v2.3 implementation-ready)

**Version:** 2.3 — post devil's advocate + T1-C2 plumbing  
**Strategy score:** **8.5/10** · **Implementation-ready:** **8.2/10** (was 7.8 before C2 plumbing)  
**Devil's advocate:** **APPROVED** — measure C2 via VSA smoke before C3  
**Baseline:** `phase6_after/` · **Checkpoint:** `phase7a_after/` (T1-A+B)  
**Target:** trust **≥7.5**

---

## Plan iteration log (review loop — no auto-implementation)

| Round | Input | Decision |
|-------|--------|----------|
| **R1** | v2.1 plan + Phase 6 smoke | Split Tier 1 into T1-A/B/C; gate on VSA |
| **R2** | `phase7a_after/` smoke (T1-A+B) | **Reorder T1-C** — pacing before retry cuts; add quality gates |
| **R3** | Devil's advocate on R2 | **APPROVED v2.2** — C1 demoted; rollback rule; VSA-only smokes |
| **R4** | Repo audit (C2 knob missing; smoke runner gap) | **v2.3** — C2 plumbing + honest scores; quality gates flagged as stretch |

**Rule:** One knob → VSA smoke → compare vs previous archive → pass or revert. **No bundling.**

---

## Executive summary

| Tier | Focus | Status | Risk |
|------|-------|--------|------|
| **Tier 1** | 429 metrics + **pacing** | T1-A+B **done** · **T1-C2 coded** · smoke **pending** | Low |
| **Tier 2** | Final verify + IPC/grounding + Xecurify coverage | **BLOCKED** | Medium |
| **Tier 3** | RC-1 shadow only | **BLOCKED** | High |

**Do not revert:** RC-37, RC-41, RC-5 snapshot.

---

## Phase 7A smoke results (T1-A + T1-B) — evidence

| Case | Phase 6 | Phase 7A | Verdict |
|------|---------|----------|---------|
| **VSA time** | 1071s | **458s** | Better |
| **VSA 429 events** | 5 (inflated) | **3** (true) | Better count, still **>2** |
| **VSA incomplete** | Y | **Y** | Fail |
| **VSA inconclusive** | 11 | **28** | **Worse** (fast-fail side effect) |
| **VSA ungrounded** | 3 | **16** | **Worse** |
| **VSA compare_items** | 36 | **13** | **Worse** (coverage loss) |
| **SSA** | complete | complete | OK |
| **Acme** | complete | complete; less inconclusive | OK |
| **Xecurify** | complete | **incomplete** (1 section no findings) | **Not 429** — Tier 2 |

**Lesson:** T1-A/B fixed **metric truth** and **runtime** but **did not reduce 429 pressure**. Cutting retries first (old C1) would **amplify** inconclusive/ungrounded. **Pacing first.**

---

## TIER 1 — completed + remaining

### T1-A — Split 429 metrics ✅ DONE

- `rate_limit_events` = 1 per logical `invoke_structured` call  
- `rate_limit_retry_attempts` = per 429 retry (diagnostics only)  
- Archive: `phase7a_after/`

### T1-B — Retry-After with cap ✅ DONE

- Honor `retry-after` / `retry-after-ms`, capped at `llm_rate_limit_backoff_max_seconds`  
- Archive: same `phase7a_after/`

---

## T1-C — Pacing & backoff (REORDERED v2.2)

**Goal:** VSA `incomplete=N`, `rate_limit_events≤2`, quality not worse than phase6 VSA.

**Apply one step → VSA-only smoke → archive `phase7a_c{N}/` → compare vs previous step.**

| Step | Change | Risk | When |
|------|--------|------|------|
| **C2** | `section_compare_inter_batch_delay_seconds`: default **0**; mistral **2.5s**; sleep **between** compare batches when >0 | **Lowest** | **CODED** — VSA smoke required |
| **C3** | `compare_rate_limit_retry_delay_seconds`: 15 → **20** (mistral profile) | Low | Only if C2 smoke: events still **>2** |
| **C3b** | `compare_deferred_retry_delay_seconds`: 20 → **25** (mistral profile) | Low | Only if C3 insufficient |
| **C4** | `section_compare_batch_size`: 4 → **3** | Medium (more RPM calls) | **Last resort** if C2–C3b still **>2** events |
| ~~C1~~ | ~~`llm_rate_limit_max_retries` 5→3~~ | **High** (fast-fail → more inconclusive) | **DEMOTED** — only if events≤2 but retries storming ops; **never** before C2–C4 |

**Files:** `config.py`, `section_compare_llm.py`, `test_config_rate_limit_profile.py`, `test_section_compare.py`.

### T1-D — VSA-only smoke runner ✅

```bash
# VSA gate (~8–12 min); default archive outputs/phase7a_c2/
python run_vsa_smoke.py

# Or explicit:
python run_phase7_smoke.py --vsa-only --output-dir outputs/phase7a_c2

# Full 4-contract (T1-G only):
python run_phase7_smoke.py --output-dir outputs/phase7_tier1_final
```

Writes `vsa_gate_summary.json` with 429 events, inconclusive, ungrounded, compare_items.

### T1-G — Tier 1 gate (VSA primary + SSA sanity)

| Metric | Phase 6 VSA | Phase 7A VSA | **Target** |
|--------|-------------|--------------|------------|
| incomplete | Y | Y | **N** |
| `rate_limit_events` | 5 | 3 | **≤ 2** |
| elapsed | 1071s | 458s | **< 600s** (keep) |
| inconclusive | 11 | 28 | **≤ 11** (stretch — pacing alone may not suffice; Tier 2 if stuck) |
| ungrounded (`artifact.ops`) | 3 | 16 | **≤ 3** (not worse than phase6) |
| compare_items | 36 | 13 | **≥ 30** |
| SSA incomplete | N | N | **N** |
| SSA elapsed | 117s | 97s | **≤ 150s** |

**Rollback rule:** If any T1-C step improves 429 count but **worsens** inconclusive, ungrounded, or compare_items vs the **previous step archive**, **revert that knob** and try next step (do not stack bad knobs).

**Do not start Tier 2 until T1-G passes on VSA + SSA sanity.**

---

## TIER 2 — Trust & grounding (after T1-G)

**Full 4-contract smoke → `phase7b_after/`** after all T2 items (one fix + unit tests each).

| Step | What | Notes |
|------|------|-------|
| **T2-0** | Xecurify 1-section coverage gap | Not backoff; fix compare/coverage path |
| **T2-1** | Final verify `gap_type`/`source` + rate-limit guard | Acme inconclusive driver |
| **T2-2** | RC-2 IPC classifier (B1 only) | Remove generic rationale markers |
| **T2-3** | RC-39 term-absent paraphrase fix | |
| **T2-4** | RC-26 backfill validation | |

### Tier 2 gate

| Metric | Phase 6 | Target |
|--------|---------|--------|
| Trust | 6.7 | **≥ 7.0** |
| Inconclusive (4-contract) | 45 | **≤ 32** |
| Ungrounded | 13 | **≤ 10** |
| Xecurify incomplete | N (phase6) | **N** |
| Acme inconclusive | 14 | **≤ 7** |

---

## TIER 3 — RC-1 shadow only (after T2-G)

Unchanged from v2.1: `evidence_sufficiency_v2_shadow_enabled` → measure mismatch **<5%** → then enable output.

---

## Implementation checklist (strict order)

```
TIER 1
 [x] T1-A   Split 429 metrics
 [x] T1-B   Retry-After with cap
 [x] T1-D   VSA smoke runner (--vsa-only, --output-dir)
 [x] T1-C2  Inter-batch delay plumbing (mistral 2.5s)
 [ ] T1-C2  VSA smoke → phase7a_c2/ (restart MCP first)
 [ ] T1-C3  Compare retry delay 15→20 (only if needed) → phase7a_c3/
 [ ] T1-C3b Deferred retry delay 20→25 (only if needed)
 [ ] T1-C4  Batch 4→3 LAST RESORT (only if still events>2)
 [ ] T1-G   4-contract smoke → phase7b_tier1/ (or phase7a_final/)
      GATE: VSA table above + SSA sanity

TIER 2 (blocked)
 [ ] T2-0 .. T2-4 → phase7b_after/

TIER 3 (blocked)
 [ ] T3-1 shadow → T3-G
```

---

## Devil's advocate sign-off (v2.2)

| Scope | Verdict |
|-------|---------|
| T1-A, T1-B | **SHIPPED** — correct semantics |
| **T1-C2 next** | **APPROVED** — lowest risk pacing |
| T1-C3, C3b | **APPROVED conditional** — one at a time |
| T1-C4 | **APPROVED last resort** |
| T1-C1 (retry cut) | **DEMOTED** — smoke shows fast-fail hurts trust |
| Tier 2 | **BLOCKED** until T1-G |
| Tier 3 | **BLOCKED** until T2-G |
| Auto-loop / implement all C steps | **REJECTED** |

**Plan score:** Strategy **8.5/10** · Implementation-ready **8.2/10** after C2 plumbing.

---

**Next action:** Restart MCP → `python run_vsa_smoke.py` → compare vs `phase7a_after/`.
