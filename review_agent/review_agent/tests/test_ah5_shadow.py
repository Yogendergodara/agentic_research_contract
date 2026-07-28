"""A-H5 shadow telemetry (log-only)."""

from __future__ import annotations

from review_agent.services.ah5_shadow import emit_ah5_shadow_event


def test_ah5_shadow_flags_playbook_b_pattern() -> None:
    event = emit_ah5_shadow_event(
        tenant_id="vsa",
        section_ref="force_majeure",
        evidence_reason="low_routing_confidence",
        candidate_titles=["Information Security Policy", "Data Privacy & Protection Policy"],
        hit_count=2,
    )
    assert event["suspected_playbook_b"] is True
    assert event["telemetry"] == "a_h5_shadow"


def test_ah5_shadow_non_commercial_not_playbook_b() -> None:
    event = emit_ah5_shadow_event(
        tenant_id="xec",
        section_ref="security_controls",
        evidence_reason="low_relevance_score",
        candidate_titles=["Information Security Policy"],
        hit_count=1,
    )
    assert event["suspected_playbook_b"] is False
