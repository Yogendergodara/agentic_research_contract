# Partial Closeout — Final Status

**Updated:** 2026-07-13  
**Parent:** [`PARTIAL_GAPS_CLOSEOUT_PLAN.md`](../../../../PARTIAL_GAPS_CLOSEOUT_PLAN.md)

## Completed in repo (automatable)

| Item | Status |
|------|--------|
| CO-0 Phase 5 commit | Done (`200d649`) |
| CO-1 manifest + apply checklist | Done — operator must copy to staging `.env` |
| CO-4 comms templates + dispatch checklist | Done — operator must send |
| CO-5 SCHEMA_V2 migration table | Done — assign named owner in ticket |
| CO-6 Phase 5b deferrals | Done |
| Phase 6 PR6a harness | Done — committed in `phase 6` commit |
| Automated test proxy (CO-2/CO-3 partial) | `test_legal_golden_scorer` + MCP gate + routing golden |

## Operator-required (cannot automate)

| Item | Action |
|------|--------|
| CO-1 apply env | Follow `STAGING_ENV_APPLY_CHECKLIST.md` on staging hosts |
| CO-2 staging smokes | Follow `STAGING_SMOKE_CHECKLIST.md` with live MCP |
| CO-3 live harness | `run_four_case_live_battery.py` / `run_legal_golden_eval.py --execute` |
| CO-4 send comms | `G3_COMMS_DISPATCH_CHECKLIST.md` |
| CO-5 owner | Assign real name on `SCHEMA_V2_CLEANUP_TICKET.md` |
| Phase 6 WP5 | Counsel sign-off worksheet |

## Deferred by design (not bugs)

| Item | Doc |
|------|-----|
| P0-2 fail-open defaults | After UI consumes flags |
| P2-4 top-level degraded | `PHASE_5B_DEFERRED_DECISIONS.md` |
| G3 hard join | Same |
| P1-1 routing ambiguity | Phase 1.5 |

## Automated verification command

```bash
cd Legal/review/review_agent && pytest tests/test_legal_golden_scorer.py -q
cd Legal/legal_ai_platform && pytest tests/test_adhoc_mcp_health_gate.py tests/test_review_routing_golden.py -q
cd Legal/review/review_agent && python scripts/run_legal_golden_eval.py
```
