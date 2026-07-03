# Phase VRA — Vendor Review Accuracy (Parser → Findings)

**ID:** `DR-PHASE-VRA`  
**Status:** **IMPLEMENTED**  
**Scope:** `document_core` parser + `review_agent` extract/merge/report — production-safe recall + verdict honesty

---

## Root causes → solutions

| ID | Root cause | Solution | Files |
|----|------------|----------|-------|
| R1 | Parser emits title-slug catch-all (`software_support_agreement`) alongside numbered sections | `collapse_redundant_top_level_sections()` after parse | `text_parser.py` |
| R2 | Preamble holds full header when numbered sections exist | Drop header-only preamble (no shall/must, &lt;2k chars) | `text_parser.py` |
| R3 | `contract_parser` hardcodes HIGH confidence | Infer confidence from section count + blob size | `graph/nodes.py` |
| R4 | Obligation types (`governing_law`, `entire_agreement`) auto-boilerplate | Substantive-text guard (shall/must, min length) | `obligation_boilerplate.py` |
| R5 | Duplicate obligations same section/span | `dedupe_obligations_by_span()` post-extract | `obligation_dedupe.py` |
| R6 | NC + COMPLIANT same quote (liability) | `arbitrate_findings()` status rank merge | `finding_dedupe.py` |
| R7 | Obligation + section findings concatenated without merge | Call arbitrate in `merge_section_findings_node` | `section_compare_nodes.py` |
| R8 | Summary reports 0 NC without coverage context | Coverage + incomplete-review line in executive summary | `reports/generator.py` |

**Out of scope (P1 follow-up):** `legacy_parallel` cutover guard, LLM clause-split 6-fallback, full vendor SSA fixture in CI.

---

## Validation

```powershell
cd d:\Ankit_legal\Legal\document_core
python -m pytest tests/test_text_parser.py tests/test_vendor_parser_collapse.py -q

cd d:\Ankit_legal\Legal\review\review_agent
python -m pytest tests/test_obligation_dedupe.py tests/test_finding_arbitration.py tests/test_obligation_boilerplate.py -q
```

---

## Operator

Re-ingest vendor contract after MCP restart so parser collapse runs at ingest.
