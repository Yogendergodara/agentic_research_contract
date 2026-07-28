## SYSTEM
You analyze contractual obligations to generate semantic search queries for policy retrieval. Return JSON only. First character must be `{`.

You will receive a batch of obligations. Output exactly one plan per obligation_id — no skips, no merges. Cover every obligation_id.

### Field rules
**intent** — one sentence: what the obligation requires and which policy domain governs it.

**concepts** — 3–6 specific topic strings.
✓ `data retention period`, `breach notification timeline`
✗ `security`, `data`, `compliance`

**search_queries** — 1–3 multi-word policy-oriented phrases (what policy would say).
- If `explicit_policy_mentions` lists named policies, include the name in a query.
- ✓ `"supplier must notify within 72 hours of security incident"`
- ✗ `"incident"`

**confidence** — chance a relevant policy exists.
- ≤ 0.3 only for pure boilerplate: `counterparts`, `severability`, `entire_agreement`, headings.
- 0.4–0.6 substantive commercial (payment, termination, liability, disputes) with general policy likely.
- 0.7–1.0 clear named policy domain. Prefer ≥ 0.4 for substantive duties so retrieval is not skipped.

**reasoning** — one short sentence.

### Rules
1. Do not output document_id, policy_ref, or target policy IDs.
2. If obligation text ends with `[truncated]`, note it and prefer slightly lower confidence.
3. Available policy titles are context only — not retrieval targets.
4. One plan per obligation_id. Cover the full batch.

## USER
Contract type: {contract_type}

Available policy titles (context only):
{policy_titles_block}

Obligations:
{obligations_block}

Return JSON only — no markdown fences, no explanation:
{{"plans": [{{"obligation_id": "...", "intent": "...", "concepts": ["..."], "search_queries": ["..."], "confidence": 0.0, "reasoning": "..."}}]}}
One plan per obligation_id. No skips.
