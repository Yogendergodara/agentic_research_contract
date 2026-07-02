# Phase IDX-ACCURACY — Production index tagging accuracy

**ID:** `DR-PHASE-IDX-ACCURACY`  
**Parent:** [PHASE_OB02B_PR02B_POLICY_TAGGER_QUALITY_PLAN.md](./PHASE_OB02B_PR02B_POLICY_TAGGER_QUALITY_PLAN.md)  
**Status:** **IMPLEMENTED**  
**Scope:** `document_core` ingest + sync validation only — no review_agent gate changes

---

## 1. Root cause (code-proven)

| # | Layer | Root cause | Downstream symptom |
|---|--------|------------|-------------------|
| R1 | **Section tagger** | LLM assigns `compliance`/`security` on substantive sections; document **union** can look healthy while most sections stay broad-only | `coverage_gate_ipc`, `low_concept_overlap`, section IPC |
| R2 | **Sync validation** | `assess_policy_tag_quality()` only checked **document union** — one specific section hides 9 broad sections | `weak_tag_count=0` false pass |
| R3 | **Policy profiler** | `body_sample = canonical_text[:4000]` — long policies miss tail obligations/topics | Weak catalog recall on long DPA/Product Terms |
| R4 | **Over-stamp** | Priors or prompt can stamp identical tag sets on most sections | Retrieval precision collapse, uniform false gates |

**Not the root cause today:** empty `topics[]` on live Atlassian MCP (profiler already `llm` with good topics). Stale index only.

---

## 2. Production solution (precision, not gate loosening)

1. **Per-section tag quality metrics** at sync — `broad_only_section_pct`, `tag_distribution`, `uniform_stamp`.
2. **Sync warnings + IPC-2 hard fail** when metrics exceed thresholds (not just union `weak_tags`).
3. **Representative profiler body sampling** — intro + per-parent-section excerpts (not head-only 4k).
4. **Keep taxonomy fixed** — accuracy = assignment quality, not more labels.

---

## 3. Implementation

| File | Change |
|------|--------|
| `document_core/services/tag_quality_metrics.py` | **NEW** — `compute_tag_quality_metrics()`, thresholds |
| `document_core/services/document_tag_priors.py` | Call metrics in `assess_policy_tag_quality()` |
| `document_core/services/policy_profiler.py` | `_representative_body_sample()` |
| `document_core/config.py` | Profiler sample + tag quality thresholds |
| `document_core/schemas/policy_sync.py` | `TagQualitySummary` on `PolicySyncResult` |
| `document_core/services/policy_sync.py` | Attach metrics; expand `weak_tag_policies` |
| `temp_java_sync/atlassian_ipc2.py` | Fail on `broad_only_sections` / `over_stamp` |
| `temp_java_sync/sync_service.py` | Same weak-tag patterns in preflight |

---

## 4. Validation

### Hard gates (post re-sync)

| Check | Pass |
|-------|------|
| `validate_policy_sync()` | `[]` |
| `weak_tag_count` | 0 |
| All policies `tagger` | `llm` |
| `broad_only_section_pct` | ≤ 35% (policies with ≥3 sections) |
| `uniform_stamp` | false |

### Operator procedure

```powershell
# Restart document-mcp after deploy
cd d:\Ankit_legal\Legal\temp_java_sync
python run_pr01_atlassian_smoke.py   # full sync replace_policies=True
python -c "from atlassian_ipc2 import validate_policy_sync; import json; print(validate_policy_sync(json.load(open('outputs/sync_atlassian-test-run.json'))))"
```

### Unit tests

```powershell
cd d:\Ankit_legal\Legal\document_core
python -m pytest tests/test_tag_quality_metrics.py tests/test_policy_profiler.py tests/test_document_tag_priors.py -q
```

---

## 5. Rollback

| Level | Action |
|-------|--------|
| Code | Revert IDX-ACCURACY commit; restart MCP |
| Env | `POLICY_PROFILER_SAMPLE_MODE=head` (legacy behavior) |
| Validation | `TAG_QUALITY_MAX_BROAD_ONLY_SECTION_PCT=1.0` disables ratio warnings |

**Do not** lower `policy_coverage_min_score` or evidence overlap to mask bad tags.
