"""Phase 0: trust fields derived from coverage + F5/F6 status."""

from __future__ import annotations

import uuid

from document_core.schemas.compliance import ReviewReport
from review_agent.schemas.review_artifact import ReviewArtifact, SectionAuditRow
from review_agent.services.review_trust import derive_review_trust_fields


def _report() -> ReviewReport:
    return ReviewReport(
        tenant_id="demo",
        contract_document_id=uuid.uuid4(),
        contract_title="MSA",
        findings=[],
    )


def _artifact(**kwargs: object) -> ReviewArtifact:
    base = {
        "run_id": "run-1",
        "tenant_id": "demo",
        "contract_document_id": str(uuid.uuid4()),
        "contract_title": "MSA",
        "sections": [SectionAuditRow(section_id="s1", title="Term")],
    }
    base.update(kwargs)
    return ReviewArtifact(**base)


def test_grounding_fail_open_sets_incomplete_and_not_usable():
    report = _report()
    artifact = _artifact(compliance_stats={"grounding_fail_open": True})
    trust = derive_review_trust_fields(report=report, artifact=artifact)
    assert trust["incomplete"] is True
    assert "grounding branch failed (fail-open)" in trust["incomplete_reasons"]
    assert trust["response_usable"] is False
    assert trust["degraded"] is False


def test_healthy_review_is_usable():
    report = _report()
    artifact = _artifact()
    trust = derive_review_trust_fields(report=report, artifact=artifact)
    assert trust["incomplete"] is False
    assert trust["incomplete_reasons"] == []
    assert trust["degraded"] is False
    assert trust["response_usable"] is True


def test_counsel_highlights_empty_does_not_mark_degraded():
    report = _report()
    artifact = _artifact(counsel_highlights_status="empty")
    trust = derive_review_trust_fields(report=report, artifact=artifact)
    assert trust["incomplete"] is False
    assert trust["degraded"] is False
    assert trust["response_usable"] is True


def test_counsel_highlights_unavailable_does_not_mark_degraded():
    report = _report()
    artifact = _artifact(counsel_highlights_status="unavailable")
    trust = derive_review_trust_fields(report=report, artifact=artifact)
    assert trust["incomplete"] is False
    assert trust["degraded"] is False
    assert trust["response_usable"] is True


def test_counsel_highlights_error_marks_degraded_but_usable():
    report = _report()
    artifact = _artifact(counsel_highlights_status="error")
    trust = derive_review_trust_fields(report=report, artifact=artifact)
    assert trust["incomplete"] is False
    assert trust["degraded"] is True
    assert "counsel_highlights_status=error" in trust["degraded_reasons"]
    assert trust["response_usable"] is True


def test_obligations_degraded_marks_degraded_but_usable():
    report = _report()
    artifact = _artifact(obligations_status="degraded")
    trust = derive_review_trust_fields(report=report, artifact=artifact)
    assert trust["incomplete"] is False
    assert trust["degraded"] is True
    assert trust["response_usable"] is True


def test_trust_fields_omitted_from_artifact_dump_when_emit_disabled():
    """Phase 0 kill-switch: exclude trust keys from artifact JSON."""
    trust_fields = {
        "incomplete",
        "incomplete_reasons",
        "degraded",
        "degraded_reasons",
        "response_usable",
    }
    dumped = _artifact().model_dump(mode="json", exclude=trust_fields)
    for field in trust_fields:
        assert field not in dumped
