# Phase VT — Verdict Trust & Routing Honesty

**ID:** `DR-PHASE-VT`  
**Status:** **IMPLEMENTED**  
**Scope:** Production-grade verdict policy — no COMPLIANT without evidence, obligation family gate, confidence calibration, actionable pipeline drops

**Prerequisite:** VRA (parser), PCOV (coverage honesty, runtime serial)

---

## Root causes → solutions

| ID | Root cause | Solution | Files |
|----|------------|----------|-------|
| **VT-1 (H1–H3)** | `grounding_downgrade_mode=keep_status_flag` keeps COMPLIANT when ungrounded | Default `inconclusive`; `verdict_require_policy_quote_*` post-gate | `config.py`, `grounding_quote.py`, `verdict_trust.py`, `nodes.py` |
| **VT-2 (H2/H5)** | `grounding_relax_compliant_empty_policy` allows COMPLIANT with empty policy quote | Default **off**; tighten relax to require policy quote when flag on | `config.py`, `quote_validate.py` |
| **VT-3 (I1/I2)** | Finding confidence 0.98 with routing 0.1 | `calibrate_finding_confidence()` caps by `routing_audit.routing_confidence` | `verdict_trust.py` |
| **VT-4 (C7)** | Family gate on section retrieval only; obligation path routes payment→ISP | `is_incompatible_policy_categories()` + validation in `validate_obligation_compare_items` | `retrieval_relevance.py`, `routing_validation.py`, `obligation_compare_nodes.py` |
| **VT-5 (G2/G3)** | `coverage_backfill` generic INCONCLUSIVE | `drop_reason` + `drop_reason_hint` in metadata | `section_coverage.py` |
| **VT-6 (J1)** | Guard skips COMPLIANT (`guard_pass_non_compliant_only`) | `verdict_trust` downgrades ungrounded COMPLIANT before report | `verdict_trust.py` |
| **VT-7 (D7)** | Catalog-gap IPC same as routing IPC | `review_outcome=catalog_gap` when rationale indicates no policy text | `verdict_trust.py`, `catalog_gap_recommendations.py` |

**Deferred (next phase):** B2 policy blob sectioning, F1 429 retry queue, K1 dimension labels, guard on all COMPLIANT rationales (LLM).

---

## Validation

```powershell
cd d:\Ankit_legal\Legal\review\review_agent
python -m pytest tests/test_verdict_trust.py tests/test_routing_validation.py tests/test_grounding_downgrade.py tests/test_retrieval_relevance.py -q
```

**Pass criteria (VSA re-run):** Zero `COMPLIANT` with `grounded=false`; payment not COMPLIANT against ISP; confidence ≤ routing confidence.

---

## Config (production defaults)

| Setting | New default |
|---------|-------------|
| `grounding_downgrade_mode` | `inconclusive` |
| `grounding_relax_compliant_empty_policy` | `false` |
| `verdict_require_policy_quote_for_compliant` | `true` |
| `verdict_cap_confidence_by_routing` | `true` |
| `verdict_min_policy_quote_chars` | `12` |
