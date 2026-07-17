# Phase 7 Baseline — Waves 1–3 Archives

**Updated:** 2026-07-13  
**Parent:** [`WAVE_1_PRODUCTION_SAFE_PLAN.md`](../../../../WAVE_1_PRODUCTION_SAFE_PLAN.md) · [`WAVE_2_PRODUCTION_SAFE_PLAN.md`](../../../../WAVE_2_PRODUCTION_SAFE_PLAN.md) · [`WAVE_3_PRODUCTION_SAFE_PLAN.md`](../../../../WAVE_3_PRODUCTION_SAFE_PLAN.md) · [`NEXT_IMPLEMENTATION_PLAN.md`](../../../../NEXT_IMPLEMENTATION_PLAN.md)  
**Owner:** Engineering + ops  
**Current status:** Wave 2 core **done** (VSA 21/21, `incomplete=N`); Wave 3 **implemented** (platform polish + counsel F5)

---

## Official baselines (pre–Wave 1)

| Archive | Scope | Trust | Accuracy | Incomplete |
|---------|-------|-------|----------|------------|
| `outputs/phase7_revert2_retest/` | 4-contract | **7.5** | **9.3** | **1/4** (VSA) |
| `outputs/phase7_vsa_post_revert/` | VSA only | — | — | Y, 429=3, compare=11 |

*Paths relative to `Legal/temp_java_sync/`.*

---

## Wave 1 — WP-SMOKE1 (VSA post-RA) ✅

**Archive:** `outputs/phase7_post_ra_verify/`  
**Command:** `python run_vsa_smoke.py --output-dir outputs/phase7_post_ra_verify`  
**Date:** 2026-07-13

| Metric | Pre-RA | Post-RA | Gate | Result |
|--------|--------|---------|------|--------|
| `rate_limit_events` | 3 | **0** | ≤2 | ✅ PASS |
| `elapsed_s` | ~458 | **574.9** | <600 | ✅ PASS |
| `compare_items` | 11 | **11** | not lower | ✅ PASS |
| `incomplete` | Y | **Y** | N | ❌ → Wave 2 |
| `inconclusive` | — | **23** | ≤11 | ❌ |
| `ungrounded` | — | **16** | ≤3 | ❌ |

**Wave 1 decision:** 429 **solved**. Incomplete = coverage/quality → Wave 2.

---

## Wave 1 — WP-SMOKE2 (4-contract post-RA) ⚠️ PARTIAL

**Archive:** `outputs/phase7_post_ra_4contract/`  
**Command:** `python run_phase7_smoke.py --output-dir outputs/phase7_post_ra_4contract`  
**Harness:** smoke timeout 900s; per-case error isolation (no abort on VSA fail)

### Results (attempt 2, 2026-07-13)

| Case | Secs | Sec | Find | 429 | Cmp | Ung | IncC | Incomplete | Notes |
|------|------|-----|------|-----|-----|-----|------|------------|-------|
| `ssa` | 133 | 8 | 14 | 0 | 11 | 1 | 4 | **N** | ✅ |
| `vsa` | — | — | — | — | — | — | — | — | ❌ 900s timeout — use SMOKE1 |
| `xecurify_nda` | 644 | 28 | 42 | 0 | 30 | 0 | 3 | **Y** | T2-0 candidate |
| `acme_nda` | 163 | 10 | 20 | 0 | 16 | 1 | 8 | **N** | T2-1 watch |

### vs baseline `phase7_revert2_retest/`

| Metric | Baseline | Post-RA | Gate | Result |
|--------|----------|---------|------|--------|
| 429 (completed + SMOKE1 VSA) | 3 on VSA | **0** | ≤2 | ✅ PASS |
| Incomplete contracts | 1/4 | **2/4** (VSA+XE) | ≤1/4 | ❌ |
| SSA sanity | — | 133s, inc=N | ≤150s | ✅ |

**Artifacts:** `multi_contract_pcov_summary.json`, per-contract `*_smoke.json`

---

## Harness changes (Wave 1, smoke-only)

| File | Change | Risk |
|------|--------|------|
| `run_phase7_smoke.py` | Default `REVIEW_AGENT_TIMEOUT_SECONDS=900`; per-case try/except | Low |
| `run_vsa_smoke.py` | Default output `phase7_vsa_latest` (not `phase7a_c2`) | Low |

No review-agent product logic changed.

---

## Wave 1 exit checklist

- [x] WP-SMOKE1 archived; 429 gate pass  
- [x] WP-SMOKE2 archived (VSA timeout documented; use SMOKE1 for VSA)  
- [x] `PHASE_7_BASELINE.md` complete  
- [x] Wave 1 conditional sign-off → **Wave 2 PR-T2-4**

---

## Wave 2 — exit archives (2026-07-13) ✅

**Official 4-contract:** `outputs/phase7_tier2_final/`  
**VSA confirm:** `outputs/phase7_t2_wave2_final/`  
**Commands:**

```bash
cd Legal/temp_java_sync
python run_vsa_smoke.py --output-dir outputs/phase7_t2_wave2_final
python run_phase7_smoke.py --output-dir outputs/phase7_tier2_final
```

### Shipped PRs

| PR | Scope |
|----|-------|
| T2-0a | RC-07 promotion eligibility widen |
| T2-0b | Final verify `compare_omitted` recovery |
| T2-G | Grounding quote repair before `keep_status_flag` |
| T2-1a | Final verify gap_type/source metadata |
| T2-1b | Unclear recompare rate-limit guard |

### Score summary

| Archive | Trust | Accuracy | Incomplete | 429 |
|---------|-------|----------|------------|-----|
| `phase7_revert2_retest/` (pre-W1) | 7.5 | 9.3 | 1/4 | 3 (VSA) |
| `phase7_post_ra_4contract/` (W1) | 8.7 | 9.8 | 2/4 | 0 |
| **`phase7_tier2_final/` (W2)** | **7.6** | **9.4** | **2/4** | **0** |

### VSA (`phase7_t2_wave2_final/`)

| Metric | Value | Gate |
|--------|-------|------|
| `sections_compared_unique` | **21/21** | ✅ |
| `incomplete` | **N** | ✅ |
| `rate_limit_events` | **0** | ✅ |
| `ungrounded` | ~11 | watch (T2-4 P2) |
| `counsel_highlights_status` | error (pre-W3) | → Wave 3 F5 |

### 4-contract (`phase7_tier2_final/`)

| Case | Incomplete | Notes |
|------|------------|-------|
| VSA | **N** | 21/21 compared |
| Acme NDA | **N** | |
| SSA | **Y** | 3-gap — Wave 2 tail |
| Xecurify NDA | **Y** | 6-gap — Wave 2 tail |

**Wave 2 decision:** VSA coverage gate **passed**. Trust 7.6 (not 8.7) — SSA/Xecurify gaps deferred to **Wave 2 tail**. Counsel `error` on all smokes → **Wave 3**.

---

## Wave 3 — platform polish + counsel F5 (2026-07-13) ✅

**Scope:** Docs + `policy_source` clarity + obligation retrieval logging + counsel soft-fail → `empty` (not `error`).

| PR | Files | Change |
|----|-------|--------|
| PCH-7 | `review_agent.py`, `models/agent.py` | Clearer `MISSING_POLICY_IDS` error + API docstrings |
| PLT-06 | `obligation_retrieval_nodes.py` | `exc_info=True` on retrieval failure |
| T2-F5 | `counsel_highlights_llm.py`, `counsel_highlights_nodes.py` | LLM/JSON fail → `status=empty`, `llm_soft_fail=true` (no false `degraded`) |

**PLT-07:** skipped — spike found `dupes: 0` on VSA smoke warnings.

**Expected post-W3 scores:** Trust **~7.5–7.7** · Incomplete **2/4** (unchanged) · `counsel_highlights_status` **≠ error**.

**Exit smokes:** `outputs/phase7_wave3_exit/` (VSA) · `outputs/phase7_wave3_4contract/` (4-contract) — **completed 2026-07-13**

### Wave 3 exit scores (`phase7_wave3_4contract/`)

| Metric | Wave 2 (`tier2_final`) | Wave 3 exit |
|--------|------------------------|-------------|
| Trust | **7.6** | **8.2** |
| Accuracy | **9.4** | **9.8** |
| Incomplete | **2/4** | **1/4** (Xecurify only) |
| 429 | **0** | **0** |
| `counsel_highlights_status` | error (all 4) | **ok / empty** (never error) |
| `degraded` (counsel) | true (all 4) | **false** (all 4) |

---

## Next action

See [`WAVE_4_PRODUCTION_SAFE_PLAN.md`](../../../../WAVE_4_PRODUCTION_SAFE_PLAN.md) **rev 6** — **WP-SCOPE-COVERAGE-FIX** then re-pilot to **2/2**.

---

## Wave 4 — progress (Path B, 2026-07-13)

**Plan:** rev 6 · **Cert path:** Path B (dev) — no external claims until Path A.

| WP | Status | Result |
|----|--------|--------|
| W0-COMMIT Wave 3 | ✅ | `5af729f` |
| Phase7 lock (Tier 1a indexed) | ✅ | Trust **8.2** · Acc **9.6** · Inc **1/4** · 429 **0** |
| WP-GOLDEN-CI | ✅ | Scorer **13/13**; dry-run 30 |
| Harness fixes | ✅ local | MCP URL + G-01/G-02 + ComplianceFinding (commit pending) |
| Root cause | ✅ code | Request-scope false incomplete — `review_coverage_summary.py:157–167` |
| WP-SCOPE-COVERAGE-FIX | ✅ | Option A — skip coverage-gap incomplete on `discovery_scope_mode=request` (5/5 tests) |
| WP-HARNESS-COMMIT | **NOW** | Commit harness + scope fix |
| WP-GOLDEN-PILOT | ⚠️ **1/2 stale** | C1 ✅ · C2 ❌ G-02 (pre-fix; re-pilot required) |
| WP-GOLDEN-EXEC | **STOPPED** | After re-pilot 2/2 + C2 mini 3/3 |

**Production safety:** Tier 1a (indexed) safe at Wave 3. Tier 1b fix implemented locally — commit + WP-C2-CONFIRM before deploy claim.

**Pilot archives (stale):** `outputs/legal_golden_pilot_c1/` · `outputs/legal_golden_pilot_c2/`
