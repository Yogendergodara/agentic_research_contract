# G3 — Review Lane Rollout Comms (Dashboard / UI / API)

**Date:** 2026-07-13  
**Audience:** Dashboard owners, UI team, Java/API client owners  
**Parent:** [`PARTIAL_GAPS_CLOSEOUT_PLAN.md`](../../../../PARTIAL_GAPS_CLOSEOUT_PLAN.md)

---

## Subject line

Review lane: use `response_usable` — not `success` alone

---

## Body (send before prod)

Phases 0–5 improved review-lane **honesty** and **ops timing**. This does **not** prove legal accuracy (Phase 6).

### Canonical field

**`response_usable`** is the only field for “safe to show as a completed review/answer.”

Do **not** use `success` alone on review-lane dashboards or alerts.

### Three truth states (still possible today)

| Situation | `success` | `response_usable` | Notes |
|-----------|-----------|-------------------|--------|
| Routing unavailable | `false` | `false` | `error_code=ROUTING_UNAVAILABLE` |
| Incomplete review (fail-open, timeout) | may be `true`* | `false` | Read `incomplete` |
| Healthy full review | `true` | `true` | |

\*With `REVIEW_STRICT_SUCCESS_ON_INCOMPLETE=true` (staging manifest), incomplete Case 2 also sets `success=false`.

### Case 1 (contract Qa)

With `CONTRACT_QA_STRICT_SUCCESS=true`: `outcome=error` ⇒ `success=false` and `response_usable=false`.

### Phase 4 — report disclaimer

Case 2/4 markdown includes **“Assistive review only”** footer. This is **not** legal sign-off or Phase 6 proof.

### Phase 5 — Case 4 MCP down

When Document MCP is down, Case 4 fails in **~5s** with `ADHOC_INGEST_FAILED` (not minutes).

### Migration checklist for clients

- [ ] Alerts/dashboards use `response_usable`
- [ ] Failure UX reads top-level `error_code`
- [ ] Findings counts use `artifacts.findings_counts` or envelope-hydrated counts
- [ ] UI shows `incomplete` / `degraded` banners when set

### References

- [`SCHEMA_V2_CLEANUP_TICKET.md`](SCHEMA_V2_CLEANUP_TICKET.md)
- [`review_orch/README.md`](../src/legal_ai_platform/review_orch/README.md)
