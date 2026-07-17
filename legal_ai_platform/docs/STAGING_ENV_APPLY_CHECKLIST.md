# Staging Env Apply Checklist (CO-1)

**Manifest:** [`REVIEW_LANE_STAGING_ENV.manifest.example`](REVIEW_LANE_STAGING_ENV.manifest.example)

## Platform — `legal_ai_platform/.env`

Copy these **uncommented** values for staging:

```env
REVIEW_INTENT_FAIL_CLOSED=true
REVIEW_LLM_RETRY_MAX=2
REVIEW_LLM_RETRY_BACKOFF_BASE_SECONDS=2.0
REVIEW_LLM_RETRY_BACKOFF_MAX_SECONDS=8.0
CONTRACT_QA_STRICT_SUCCESS=true
REVIEW_STRICT_SUCCESS_ON_INCOMPLETE=true
REVIEW_INTENT_LLM_TIMEOUT_SECONDS=15
ADHOC_MCP_HEALTH_GATE_ENABLED=true
DOCUMENT_MCP_HEALTH_TIMEOUT_SECONDS=5
```

## Review agent — `review/review_agent/.env`

```env
REVIEW_EMIT_TRUST_FLAGS=true
REVIEW_AGENT_TIMEOUT_SECONDS=600
REVIEW_AGENT_TIMEOUT_MAX_SECONDS=3600
OBLIGATION_ROUTING_ENABLED=false
```

## Acceptance

- [ ] Deploy owner reviewed manifest
- [ ] Staging `.env` files updated (both services)
- [ ] Restart platform + review agent after apply
- [ ] Prod documented but **not** applied until CO-2 passes

## Rollback

```env
ADHOC_MCP_HEALTH_GATE_ENABLED=false
REVIEW_INTENT_FAIL_CLOSED=false
```
