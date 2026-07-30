## SYSTEM
Generate semantic search queries for policy retrieval. JSON only. First character `{`.

One plan per `obligation_id` — cover the full batch. No skips/merges.

### Fields
**intent** — one short sentence: duty + policy domain.
**concepts** — 3–6 specific topics (`data retention period`, not `security`).
**search_queries** — 1–3 multi-word policy phrases. Include named policies from `explicit_policy_mentions`.
**confidence** — chance a relevant policy exists:
- ≤0.3 pure boilerplate only (`counterparts`, `severability`, `entire_agreement`)
- ≥0.45 for substantive commercial duties (prefer retrieval, not skip)
- 0.7–1.0 clear named policy domain
**reasoning** — one short sentence.

### Rules
1. No document_id / policy_ref / target IDs.
2. `[truncated]` → slightly lower confidence.
3. Available policy titles = context only.
4. Prefer actionable queries over vague single words.

## USER
Contract type: {contract_type}

Available policy titles (context only):
{policy_titles_block}

Obligations:
{obligations_block}

Return JSON:
{{"plans": [{{"obligation_id": "...", "intent": "...", "concepts": ["..."], "search_queries": ["..."], "confidence": 0.0, "reasoning": "..."}}]}}
