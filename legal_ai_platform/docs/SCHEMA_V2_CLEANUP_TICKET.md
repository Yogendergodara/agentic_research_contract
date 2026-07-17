# SCHEMA_V2_CLEANUP — Review lane response schema

**Ticket ID:** SCHEMA_V2_CLEANUP  
**Filed:** Phase 3 (2026-07-12)  
**Status:** Open — client migration required before code removal  
**Owner:** Platform API / Review lane — **assign:** _product owner name_  
**Target release:** v_next+2 (after `response_usable` adoption window; target **2026-Q4** placeholder)

## Migration tasks (CO-5)

| Task | Owner | Status |
|------|-------|--------|
| OpenAPI / gateway docs — document `response_usable`, `error_code`, `findings_counts` | Platform API | Open |
| Java client — migrate review lane off `success` for reliability | Java client | Open |
| UI — read top-level `incomplete`, `degraded`, `response_usable` | UI team | Open |
| Dashboards — alerts on `response_usable=false` | Ops/analytics | Open |
| Changelog deprecation notice for `success` on review lane | Release | Open |

## Summary

Phase 3 added additive top-level mirrors (`response_usable`, `error_code`, etc.) and `artifacts.findings_counts`. This ticket tracks removal of duplicate/legacy paths once clients migrate.

## Deprecation checklist

| # | Item | Migration |
|---|------|-----------|
| 1 | `agent` field for mode | Use `artifacts.review_mode` |
| 2 | Duplicate trust in artifacts | Read top-level `response_usable`, `incomplete`, `degraded` only |
| 3 | `success` as reliability | Use `response_usable` for dashboards/alerts |
| 4 | Fragmented case payloads | Optional `artifacts.review_result` namespace |
| 5 | Client migration | Java/UI: `error_code`, `findings_counts.total` / `.critical` |

## Acceptance (when implementing)

- [ ] OpenAPI / gateway docs updated  
- [ ] Java client migrated off `success` for review lane  
- [ ] UI reads top-level trust fields  
- [ ] One-release deprecation notice in changelog  
- [ ] `artifacts.report` shape unchanged (session memory, gateway)

## Non-goals

- Phase 3 did not break `artifacts.report`, `contract_qa`, or `scoped_check` shapes.
- Legal accuracy proof remains Phase 6.

## References

- [`review_orch/README.md`](../src/legal_ai_platform/review_orch/README.md) — Response contract (Phase 3)
- [`PHASE_3_PRODUCTION_SAFE_PLAN.md`](../../../../PHASE_3_PRODUCTION_SAFE_PLAN.md) — Parent plan (repo root)
