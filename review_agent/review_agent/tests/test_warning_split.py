"""Phase A — counsel vs operator warning split."""

from __future__ import annotations

from review_agent.reports.warning_split import (
    _COUNSEL_HIGHLIGHTS_COUNSEL_LINE,
    split_counsel_and_ops_warnings,
)


def test_demote_config_runtime_classifier_ingest():
    warnings = [
        "config_advisory:warn:E2:empty allowlist",
        "runtime:auto_serial enabled",
        "section 10.1 classifier note (categories=['governing_law']): lexical_first",
        "section 10.2 classifier fallback (categories=['general']): boilerplate_skip",
        "ingested contract from contract_text before review",
        "contract will be ingested from contract_text before review",
        "real counsel risk signal",
    ]
    counsel, ops = split_counsel_and_ops_warnings(warnings)
    assert counsel == ["real counsel risk signal"]
    assert len(ops) == 6
    assert all(not w.startswith("config_advisory:") for w in counsel)
    assert all("runtime:" not in w for w in counsel)


def test_demote_omitted_arbitrate_gap_coverage():
    warnings = [
        "obligation compare omitted for 3 section(s) under coverage gate",
        "obligation compare returned >2 items for: a, b",
        "arbitrated 4 finding pair(s)",
        "post-gap arbitrate removed 2",
        "post-grounding arbitrate removed 1",
        "final gap verify marked 3 unclear",
        "policy coverage gate skipped section 12",
        "off-topic policy hit dropped for obligation x",
        "topic mismatch guard downgraded 1 finding",
        "section coverage backfill applied",
        "deduped 5 findings across policies",
        "promoted to compare_omitted: s1",
        "2 unclear finding(s) routed to gap verify",
        "not eligible for re-compare: low confidence",
    ]
    counsel, ops = split_counsel_and_ops_warnings(warnings)
    assert counsel == []
    assert len(ops) == len(warnings)


def test_force_keep_ungrounded_over_demote():
    warnings = [
        "finding ungrounded: f-123 (also mentions dropped something)",
        "grounding failed for quote validate",
        "obligation extract LLM failed for section 4",
        "REVIEW INCOMPLETE: rate limits",
        "obligation compare omitted for section 9",
    ]
    counsel, ops = split_counsel_and_ops_warnings(warnings)
    assert len(counsel) == 4
    assert any("finding ungrounded" in w for w in counsel)
    assert any("grounding failed" in w for w in counsel)
    assert ops == ["obligation compare omitted for section 9"]


def test_counsel_highlights_unavailable_demoted_with_stable_counsel_line():
    warnings = [
        "counsel_highlights unavailable: Expecting value: line 1 column 1 (char 0)",
        "counsel_highlights unavailable: second fail",
    ]
    counsel, ops = split_counsel_and_ops_warnings(warnings)
    assert counsel == [_COUNSEL_HIGHLIGHTS_COUNSEL_LINE]
    assert len(ops) == 2
    assert all(w.startswith("counsel_highlights unavailable:") for w in ops)


def test_demote_live_phase_ac_leftover_telemetry():
    """Live A+C smoke leftovers — pipeline count/backfill/fence, not counsel risk."""
    warnings = [
        "obligation 4-o0: policy b2fba56e-0e00-590f-b94b-aa9e8f8f3e39 outside candidate fence",
        "7 contract section(s) had no retrieved policy context.",
        "coverage backfill added for section 1",
        "coverage backfill added for section 3",
        "finding downgraded to INCONCLUSIVE (guard failed): data_retention",
        "finding ungrounded: f-1",
    ]
    counsel, ops = split_counsel_and_ops_warnings(warnings)
    assert counsel == [
        "finding downgraded to INCONCLUSIVE (guard failed): data_retention",
        "finding ungrounded: f-1",
    ]
    assert len(ops) == 4
    assert all(
        "coverage backfill" in w or "policy context" in w or "candidate fence" in w for w in ops
    )


def test_xec_like_warn_list_counsel_count_far_below_68():
    """Spot-check: W5b Xec-style flood → counsel ≪ 68 after v1b denylist."""
    warnings = [
        "contract will be ingested from contract_text before review",
        "config_advisory:warn:E2:OBLIGATION_ROUTING_ENABLED=true with empty tenant allowlist",
        "config_advisory:warn:E3:REVIEW_PIPELINE_MODE=parallel_hybrid",
        "config_advisory:warn:E4b:SECTION_COMPARE_CONCURRENCY=2",
        "ingested contract from contract_text before review",
        "obligation dedupe removed 24 duplicate span(s)",
        "section 10.1 classifier note (categories=['governing_law']): lexical_first",
        "section 10.2 classifier fallback (categories=['general']): boilerplate_skip",
        "obligation compare omitted for section 3.1",
        "obligation compare omitted for section 3.2",
        "obligation compare omitted for section 4.1",
        "arbitrated 12 finding pair(s)",
        "final gap verify: 4 sections",
        "policy coverage gate: skipped weak hits",
        "finding ungrounded: f-abc contract quote missing",
        "some unexpected product warning for counsel",
    ]
    # Pad to ~68 telemetry-like lines
    for i in range(50):
        warnings.append(f"obligation compare omitted for section pad-{i}")
    counsel, ops = split_counsel_and_ops_warnings(warnings)
    assert len(warnings) >= 60
    assert len(counsel) <= 5
    assert any("finding ungrounded" in w for w in counsel)
    assert "some unexpected product warning for counsel" in counsel
    assert len(ops) >= 60
