# Phase PCOV — Policy Coverage, Retrieval Honesty & Review Completeness

**ID:** `DR-PHASE-PCOV`  
**Status:** **IMPLEMENTED**  
**Scope:** `review_agent` runtime posture, retrieval relevance, obligation routing, report — production-safe fixes for all contracts (not per-contract scripts)

**Prerequisite:** Phase VRA (parser collapse, finding arbitration, extract coverage line)

---

## Problem statement

VSA golden run (21 sections, 3 full policy blobs) exposed gaps **after** VRA:

| Priority | Symptom | Impact |
|----------|---------|--------|
| P0 | 8/21 sections produced **zero findings** (429 / compare_failed) | Silent 38% skip; report shows 0 NC |
| P0 | Payment → Privacy, FM → Security, Notices → Security mismatches | False IPC or weak compare |
| P1 | `parallel_hybrid` + concurrency advisories **warn only** | 429 bursts on large contracts |
| P1 | Low routing confidence (0.1–0.3) still compares when retrieval gates pass | Wrong-family obligation compares |
| P2 | IPC does not say *which* policy to add | Org cannot act on gaps |
| P2 | No org-level coverage block (compared / failed / rate limits) | Executive summary misleading |

---

## Root causes → solutions

| ID | Root cause | Solution | Files |
|----|------------|----------|-------|
| **PCOV-1** | E3/E4b advisories never change pipeline mode; large contracts keep parallel compare burst | `apply_runtime_review_adjustments()` — auto `serial`, `section_compare_concurrency=1`, cap obligations ≥15 sections; `set_runtime_review_override()` for review scope | `runtime_review_adjustment.py`, `config.py`, `review_graph.py` |
| **PCOV-2** | `compare_failed` / 429 not surfaced in executive summary | `summarize_review_coverage()` — sections compared vs degraded, rate-limit events, `REVIEW_INCOMPLETE` when compare gaps | `review_coverage_summary.py`, `generator.py` |
| **PCOV-3** | `_INCOMPATIBLE_SECTION_CATEGORIES` only governing_law↔incident + notices↔incident | Payment↔privacy-only, indemnity/liability↔privacy-only, FM title↔security/incident, notices↔security | `retrieval_relevance.py` |
| **PCOV-4** | IPC gaps lack actionable org guidance | `policy_recommendations_for_categories()` on no-policy / playbook_gap findings | `catalog_gap_recommendations.py`, `section_merge.py` |
| **PCOV-5** | `gates_pass` with routing confidence 0.1–0.3 bypasses IPC branch | `obligation_compare_min_routing_confidence` — weak routes IPC unless catalog-strong defer | `config.py`, `evidence_sufficiency.py` |
| **PCOV-6** | No policy-library coverage rollup in report | Org coverage block: discovered policies, degraded sections, recommended additions | `review_coverage_summary.py`, `generator.py` |

**Deferred (P1 follow-up, not PCOV):** policy ingest sectioning for 10k-char single blobs (B3), confidence calibration on weak preamble quotes (D5), commercial-clause boilerplate skip.

---

## Validation

```powershell
cd d:\Ankit_legal\Legal\review\review_agent
python -m pytest tests/test_runtime_review_adjustment.py tests/test_retrieval_relevance.py tests/test_evidence_sufficiency.py tests/test_catalog_gap_recommendations.py tests/test_report_generator.py -q
```

End-to-end (optional, requires Document MCP + keys):

```powershell
cd d:\Ankit_legal\Legal\temp_java_sync
python run_vra_vendor_suite.py
```

**Pass criteria:** VSA executive summary reports degraded/compare-failed sections; no payment→privacy compare items; runtime warnings include `runtime:auto_serial` when applicable.

---

## Operator notes

- Default `REVIEW_PIPELINE_MODE=serial` is safe; PCOV-1 still downshifts when env forces `parallel_hybrid` on ≥12-section contracts.
- Re-ingest does **not** change policy blob sectioning (B3 deferred); family gate + IPC recommendations improve honesty without ingest changes.
