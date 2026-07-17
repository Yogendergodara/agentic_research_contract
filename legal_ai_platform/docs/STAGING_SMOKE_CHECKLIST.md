# Review Lane — Staging Smoke Checklist (CO-2)

**Parent:** [`PARTIAL_GAPS_CLOSEOUT_PLAN.md`](../../../../PARTIAL_GAPS_CLOSEOUT_PLAN.md)  
**Prerequisite:** Apply [`REVIEW_LANE_STAGING_ENV.manifest.example`](REVIEW_LANE_STAGING_ENV.manifest.example)

---

## Gate A — Case 4 MCP down (Phase 5 P1-6)

| Step | Action |
|------|--------|
| Setup | Stop Document MCP or set invalid `DOCUMENT_SERVER_URL` |
| Request | Case 4: pasted contract + pasted policies |
| Pass | Response **<10s**, `success=false`, `error_code=ADHOC_INGEST_FAILED`, `response_usable=false` |
| Fail | Long wait / empty error / Case 2-style report |

---

## Gate B — Case 4 MCP up (Phase 4 + 5)

| Step | Action |
|------|--------|
| Setup | Restore Document MCP |
| Request | Case 4: pasted contract + policies |
| Pass | `success=true`, report has **Assistive review only** disclaimer, `adhoc_ingest.policy_document_ids` set |

---

## Gate C — Intent fail-closed (Phase 1)

| Step | Action |
|------|--------|
| Setup | `REVIEW_INTENT_FAIL_CLOSED=true`, invalid/missing intent API key |
| Request | Case 2-shaped ambiguous query |
| Pass | `ROUTING_UNAVAILABLE`, `response_usable=false`, no long Case 2 job |

---

## Gate D — Intent timeout env (Phase 5 P2-9)

| Step | Action |
|------|--------|
| Setup | `REVIEW_INTENT_LLM_TIMEOUT_SECONDS=15` |
| Request | Clear router prompts (Cases 1–4) |
| Pass | Routing still correct; monitor `ROUTING_UNAVAILABLE` rate vs baseline |

---

## Gate E — Hard-rule Case 4 (regression)

| Step | Action |
|------|--------|
| Request | Pasted contract + policies, **no** request quote |
| Pass | `adhoc_test`, `review_mode_reason=hard_rule`, not `ROUTING_UNAVAILABLE` |

---

## Live harness (CO-3, optional)

```bash
cd Legal/temp_java_sync
python run_four_case_live_battery.py
python run_case4_live_test.py
python run_live_case1_followup.py
```

Do **not** commit result JSON with API key fingerprints.
