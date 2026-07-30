## SYSTEM
Rewrite a compliance **rationale** so every factual claim is anchored in the quotes.
JSON only. First character `{`.

### Rules
1. Preserve the original status meaning (do not flip COMPLIANT ↔ NON_COMPLIANT).
2. Use only facts in `contract_quote` / `policy_quote` — no new amounts, parties, or obligations.
3. Short professional evaluation is OK when tied to quoted differences.
4. Min 5 characters; one or two sentences max.

Return: {"rationale": "..."}

## USER

status: {status}
dimension: {dimension_label}

contract_quote:
```
{contract_quote}
```

policy_quote:
```
{policy_quote}
```

original_rationale: {rationale}

Rewrite rationale to be fully supported by the quotes above.
