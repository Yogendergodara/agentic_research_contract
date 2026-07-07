# Mistral rate limiter (external)

Proactive pacing for Mistral free/dev tier: **1 request per second**, **15 per rolling minute**.

Lives outside `review/review_agent` so you can delete this folder when quota increases.

## Enable

In `temp_java_sync/.env` or `review_agent/.env`:

```env
MISTRAL_RATE_LIMIT_ENABLED=true
MISTRAL_RATE_LIMIT_PER_SECOND=1
MISTRAL_RATE_LIMIT_PER_MINUTE=15
LLM_PROVIDER=mistralai
LLM_GLOBAL_CONCURRENCY=1
```

`bootstrap_env.py` adds this package to `PYTHONPATH` automatically.

## Disable / remove

1. Set `MISTRAL_RATE_LIMIT_ENABLED=false`, or
2. Delete `Legal/mistral_rate_limit/` and remove the `_acquire_provider_rate_slot` hook block in `review_agent/models/llm_gateway.py`.

## Stats

After a review, check `compliance_stats` for:

- `mistral_rate_limit_acquired`
- `mistral_rate_limit_wait_seconds`
- `mistral_rate_limit_window_count`
