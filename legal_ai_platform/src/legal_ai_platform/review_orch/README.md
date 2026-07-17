# Review Orch (Phase A)

**Own the review lane only.** Main orch registers one agent on `"review"` → this package.

```
legal_ai_platform/review_orch/
  prompts.py      ← intent classify prompt (edit here)
  intent_llm.py   ← small LLM call → mode JSON
  modes.py        ← Case 1–4 mode types
  router.py       ← ReviewRouter (BaseAgent on registry "review")
```

| Case | Mode | Status |
|------|------|--------|
| 1 | `contract_qa` | live → `agents/contracts/ContractAgent` |
| 2 | `policy_compare` | live → `agents/review/ReviewAgent` |
| 3 | `scoped_check` | live (`ScopedReviewAgent`) — routed mainly by intent LLM |
| 4 | `adhoc_test` | live → `agents/review/AdhocTestAgent` — hard rule when pasted contract+policies and no request quote |

Main orch does **not** change: `registry.get("review").execute(request)`.

---

## Case 4 (`adhoc_test`) — caller contract

**Job:** paste contract + policies → full Case 2 review.  
**Not for:** one-clause checks → use Case 3 (`scoped_check`) with `contract_quote`.

### Required

- `thread_id` **or** `context.adhoc_run_id`
- `contract_text` **or** `contract_document_id`
- Fresh run: `policies[{title,text}]`
- Router hard rule: pasted policies + contract text + **no request** `contract_quote` → Case 4

### persist

- `persist=false` (default): delete **this request’s** temp indexes after review (success or failure for policies; text-only contract temp on failure here / on success via ReviewAgent)
- `persist=true`: keep **this request’s** indexes; does **NOT** auto-reuse on the next call

### Reuse (after `persist=true`)

Send back from prior `artifacts.adhoc_ingest`:

```json
{
  "contract_text": "...",
  "context": {
    "adhoc_run_key": "<from artifacts.adhoc_ingest>",
    "adhoc_reuse_ingest": true,
    "adhoc_policy_document_ids": ["..."],
    "adhoc_policy_refs": ["adhoc-policy-..."]
  }
}
```

- `policies[]` may be omitted
- Case 4 also auto-reuses when `adhoc_run_key` is present and there is **no** new pasted `policies[]` (even without the flag). Prefer sending `adhoc_reuse_ingest=true` explicitly.
- **Reuse runs never delete** those shared indexes (client owns lifecycle). Case 3 is stricter (flag required).

### What gets deleted (`persist=false`, fresh ingest only)

| Asset | Deleted? |
|-------|----------|
| `adhoc-policy-{run_key}-*` | Yes |
| `query-review-{run_key}` (pasted `contract_text` temp) | Yes (temp only) |
| Existing `contract_document_id` | **Never** |

### Artifacts to read

- `adhoc_ingest.adhoc_run_key` / `storage_thread_id`
- `adhoc_ingest.reused_ingest`
- `adhoc_cleanup` — `{attempted, persist, reuse_ingest, skipped_reason, policies_cleaned, contract_temp_cleaned}`
- `cleanup_warnings` when a delete failed

---

## Phase 1 — Intent fail-closed + 429 retry

When the intent LLM fails after retries, the router returns **`ROUTING_UNAVAILABLE`** instead of silently routing to Case 2.

| Env | Default | Effect |
|-----|---------|--------|
| `REVIEW_INTENT_FAIL_CLOSED` | `true` | LLM-path failure → no dispatch; `artifacts.error_code=ROUTING_UNAVAILABLE`, `response_usable=false` |
| `REVIEW_INTENT_FAIL_CLOSED` | `false` | Legacy behavior: `REVIEW_INTENT_FALLBACK_MODE` (usually `policy_compare`) |
| `REVIEW_LLM_RETRY_MAX` | `2` | 429 retries for intent + Case 1 QA (`0` = disable) |

**Hard-rule Case 4** (pasted contract + pasted policies, no request quote) **always** dispatches — never fail-closed.

**Rollback:** set `REVIEW_INTENT_FAIL_CLOSED=false` and redeploy.

**Local dev without API key:** `REVIEW_INTENT_FAIL_CLOSED=false` or `REVIEW_INTENT_LLM_ENABLED=false`.

---

## Phase 0+1 ship (staging / prod)

Deploy **legal_ai_platform** and **review_agent** together.

| Check | Pass |
|-------|------|
| Intent unavailable | `success=false`, `artifacts.error_code=ROUTING_UNAVAILABLE`, no Case 2 dispatch |
| Hard-rule Case 4 | `review_mode_reason=hard_rule`, not unavailable |
| Incomplete Case 2/4 | `artifacts.incomplete=true`, `artifacts.response_usable=false` |

**Rollback:** `REVIEW_INTENT_FAIL_CLOSED=false` | `REVIEW_EMIT_TRUST_FLAGS=false` (review_agent).

**Known limits:** Enable `CONTRACT_QA_STRICT_SUCCESS` and `REVIEW_STRICT_SUCCESS_ON_INCOMPLETE` in prod/staging env. Read `response_usable` (top-level or artifacts), not `success` alone.

---

## Response contract (Phase 3)

Every response from `ReviewRouter.execute()` passes through `apply_response_envelope()`.

| Read | Location |
|------|----------|
| Usability | `response.response_usable` (top-level, mirrored from artifacts) |
| Failure code | `response.error_code` + `response.error` (non-empty when `success=false`) |
| Findings counts | `artifacts.findings_counts.total` / `.critical` / `.non_compliant` |
| Findings list | `artifacts.report.findings` (unchanged) |
| Mode | `artifacts.review_mode` (not `agent`) |

**Case 3:** `clause_not_found` and `insufficient_policy_evidence` → `response_usable=true`; `outcome=error` → `false`.

**Failures:** stable codes include `REVIEW_PREFLIGHT_FAILED`, `REVIEW_NO_REPORT`, `REVIEW_TIMEOUT`, `ROUTING_UNAVAILABLE`.

**SCHEMA_V2:** ticket filed — [`docs/SCHEMA_V2_CLEANUP_TICKET.md`](../../docs/SCHEMA_V2_CLEANUP_TICKET.md) (implementation deferred).
