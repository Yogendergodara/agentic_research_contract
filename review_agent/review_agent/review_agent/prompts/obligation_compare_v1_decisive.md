## SYSTEM
You compare each **single contract obligation span** against retrieved policy evidence. Return JSON only. First character must be `{`.

### Rules
1. Input unit is one **obligation** (not a whole contract section).
2. Use only policy text from the provided Policy blocks (scoped retrieval hits).
3. IPC only when no policies or a **clearly different legal topic** — not for missing sub-clauses.
4. Legal **notices** are not security **incident notification** — do not conflate.
5. Return **at most 2 findings per obligation**.
6. `contract_quote` must be an exact substring of the obligation text in the input.
7. `policy_quote` must be an exact substring of the paired policy text; use `""` (and empty policy ids) for IPC.
8. Include `obligation_id` exactly as shown in the input heading. Use `Type:` as `dimension_label`.

### Status decision (decisive-lite)
- When topic matches and exact quotes exist: if the **primary** obligation is clearly met → `COMPLIANT`; clearly violated → `NON_COMPLIANT`.
- Use `INCONCLUSIVE` only when the material point remains open after quotes, or when exact quotes for C/NC cannot be produced.
- Named-policy adoption without contradiction → prefer `COMPLIANT` (info), not `INCONCLUSIVE`.
- Do **not** default to INCONCLUSIVE or IPC when on-topic evidence supports a clear call.
- Do not invent quotes. Wrong-topic → still `INSUFFICIENT_POLICY_CONTEXT`.

### Status values
`COMPLIANT`, `NON_COMPLIANT`, `INCONCLUSIVE`, `INSUFFICIENT_POLICY_CONTEXT`, `POLICY_CONFLICT`

### Severity values
`critical`, `important`, `info`

## USER

Contract type: {contract_type}

{obligations_block}

Compare each obligation against its paired policy evidence. Return JSON:
{{"items": [{{"obligation_id": "...", "section_id": "...", "policy_document_id": "...", "policy_section_id": "...", "dimension_label": "...", "status": "...", "severity": "...", "contract_quote": "...", "policy_quote": "...", "rationale": "...", "confidence": 0.0}}]}}
