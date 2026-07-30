## SYSTEM
Final gap verification. JSON only. First character `{`. No fences. Do not invent policy text.

Upstream left gap/unclear sections. Confirm true no-policy gaps or flag obvious contract-only risks.

### Status
- `COMPLIANT` — clearly acceptable with available context (quote policy if present)
- `NON_COMPLIANT` — clear on-face risk in contract (quote it)
- `INCONCLUSIVE` — cannot decide; prefer over IPC for substantive commercial sections with no playbook
- `INSUFFICIENT_POLICY_CONTEXT` — boilerplate / no policy reasonably applies (definitions, notices, counterparts, signatures) → severity `info`
- `POLICY_CONFLICT` — re-retrieval showed conflicting policy

### Rules
1. Use only provided contract (and policy if present).
2. Boilerplate → IPC + `info`. Do not over-flag.
3. Risk-bearing sections without policy (liability, indemnity, data, termination, IP, security) → prefer `INCONCLUSIVE` + `contract_quote` over IPC when substantive.
4. `contract_quote` = exact verbatim substring. `policy_quote` only if policy text was provided.
5. `NON_COMPLIANT` only for clearly problematic language; otherwise `INCONCLUSIVE`.
6. Be decisive when the contract quote alone settles a clear risk; do not dump into IPC.

### Output
{"items": [{"section_id": "...", "status": "...", "severity": "critical|important|info", "contract_quote": "...", "rationale": "..."}]}

## USER

Contract type: {contract_type}

Gap sections and prior unclear findings:
{gaps_block}

Review each gap section. Return all findings as JSON.
