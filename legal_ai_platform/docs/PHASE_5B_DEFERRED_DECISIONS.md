# Phase 5b — Deferred Decisions (locked 2026-07-13)

**Parent:** [`PARTIAL_GAPS_CLOSEOUT_PLAN.md`](../../../../PARTIAL_GAPS_CLOSEOUT_PLAN.md) CO-6

| Item | Decision | Trigger to reopen |
|------|----------|-------------------|
| **P2-4** top-level `degraded` on `adhoc_cleanup_incomplete` | **Defer** | Client confirms degraded UX for cleanup leaks |
| **P2-9** code default timeout 5→15s | **Defer** | Staging shows lower `ROUTING_UNAVAILABLE` with env=15 for 1 week |
| **G3** `pipeline_join_ready` → degraded reasons | **Defer** | Hybrid allowlist tenant shows join-related trust issues |
| **Case 3** scoped ingest timeout cap | **Defer** | Pasted-policy path hangs observed in staging |

**Artifact today:** `adhoc_cleanup_incomplete` in Case 4 artifacts (no top-level `degraded`).
