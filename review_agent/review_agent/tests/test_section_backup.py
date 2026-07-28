"""Fix B — section_backup_require_trusted_decisive (default OFF)."""

from __future__ import annotations

from uuid import uuid4

from document_core.schemas.chunk import ChunkRole, DocumentKind, IndexedChunk
from document_core.schemas.compliance import ComplianceFinding, ComplianceStatus, Severity
from review_agent.config import ReviewSettings
from review_agent.graph.section_compare_nodes import (
    _ipc_fallback_section_ids,
    _sections_for_legacy_compare,
)
from review_agent.services.section_backup import (
    finding_is_trusted_decisive,
    section_ids_needing_backup_for_untrusted_decisive,
)


def _finding(
    *,
    section_id: str,
    status: ComplianceStatus,
    policy_title: str = "Customer Agreement",
    product_family: str | None = None,
) -> ComplianceFinding:
    meta: dict = {"policy_title": policy_title}
    if product_family is not None:
        meta["product_family"] = product_family
    return ComplianceFinding(
        finding_id=f"f-{section_id}-{status.value}",
        dimension_id=f"{section_id}:obl",
        dimension_label=f"Section {section_id}",
        status=status,
        severity=Severity.IMPORTANT,
        contract_section_id=section_id,
        rationale="test",
        metadata=meta,
    )


def _section(section_id: str, title: str = "") -> IndexedChunk:
    return IndexedChunk(
        chunk_id=f"c-{section_id}",
        document_id=uuid4(),
        tenant_id="demo",
        kind=DocumentKind.CONTRACT,
        chunk_role=ChunkRole.PARENT,
        section_id=section_id,
        section_path=section_id,
        title=title or f"Section {section_id}",
        text=f"Body for {section_id}." * 5,
    )


def _ipc_settings(**overrides) -> ReviewSettings:
    base = {
        "obligation_routing_enabled": True,
        "obligation_compare_enabled": True,
        "obligation_section_cutover_mode": "ipc_fallback",
        "obligation_routing_tenant_allowlist": "",
    }
    base.update(overrides)
    return ReviewSettings(**base)


def test_finding_off_family_nc_is_untrusted():
    finding = _finding(
        section_id="15",
        status=ComplianceStatus.NON_COMPLIANT,
        policy_title="Acme AI Terms",
        product_family="ai",
    )
    assert not finding_is_trusted_decisive(
        finding,
        section_title="Limitation of Liability",
    )


def test_finding_core_nc_is_trusted_on_general_section():
    finding = _finding(
        section_id="15",
        status=ComplianceStatus.NON_COMPLIANT,
        policy_title="Customer Agreement",
        product_family="core",
    )
    assert finding_is_trusted_decisive(
        finding,
        section_title="Limitation of Liability",
    )


def test_backup_ids_only_when_untrusted_decisive():
    findings = [
        _finding(
            section_id="15",
            status=ComplianceStatus.NON_COMPLIANT,
            policy_title="Acme AI Terms",
            product_family="ai",
        ),
        _finding(
            section_id="10",
            status=ComplianceStatus.COMPLIANT,
            policy_title="Customer Agreement",
            product_family="core",
        ),
        _finding(
            section_id="8",
            status=ComplianceStatus.INCONCLUSIVE,
            policy_title="Customer Agreement",
            product_family="core",
        ),
    ]
    need = section_ids_needing_backup_for_untrusted_decisive(
        findings,
        section_titles_by_id={
            "15": "Limitation of Liability",
            "10": "Confidentiality",
            "8": "Notices",
        },
    )
    assert need == {"15"}


def test_ipc_fallback_flag_off_ignores_off_family_nc():
    state = {
        "obligation_findings": [
            _finding(
                section_id="15",
                status=ComplianceStatus.NON_COMPLIANT,
                policy_title="Acme AI Terms",
                product_family="ai",
            ).model_dump(mode="json")
        ],
        "section_review_sections": [
            _section("15", "Limitation of Liability").model_dump(mode="json")
        ],
    }
    settings = _ipc_settings(section_backup_require_trusted_decisive=False)
    assert _ipc_fallback_section_ids(state, settings) == set()


def test_ipc_fallback_flag_on_includes_off_family_nc():
    state = {
        "obligation_findings": [
            _finding(
                section_id="15",
                status=ComplianceStatus.NON_COMPLIANT,
                policy_title="Acme AI Terms",
                product_family="ai",
            ).model_dump(mode="json")
        ],
        "section_review_sections": [
            _section("15", "Limitation of Liability").model_dump(mode="json")
        ],
    }
    settings = _ipc_settings(section_backup_require_trusted_decisive=True)
    assert _ipc_fallback_section_ids(state, settings) == {"15"}


def test_legacy_compare_flag_off_skips_section_with_off_family_nc():
    sections = [_section("15", "Limitation of Liability"), _section("99", "Other")]
    state = {
        "tenant_id": "tenant-a",
        "obligations": [
            {"obligation_id": "15-o0", "section_id": "15", "text": "Liability cap."},
        ],
        "obligation_findings": [
            _finding(
                section_id="15",
                status=ComplianceStatus.NON_COMPLIANT,
                policy_title="Acme AI Terms",
                product_family="ai",
            ).model_dump(mode="json")
        ],
        "section_review_sections": [s.model_dump(mode="json") for s in sections],
        "compliance_stats": {},
    }
    settings = _ipc_settings(section_backup_require_trusted_decisive=False)
    selected, forced = _sections_for_legacy_compare(sections, state, settings)
    assert [s.section_id for s in selected] == ["99"]
    assert forced == 0


def test_legacy_compare_flag_on_forces_backup_for_off_family_nc():
    sections = [_section("15", "Limitation of Liability"), _section("99", "Other")]
    state = {
        "tenant_id": "tenant-a",
        "obligations": [
            {"obligation_id": "15-o0", "section_id": "15", "text": "Liability cap."},
        ],
        "obligation_findings": [
            _finding(
                section_id="15",
                status=ComplianceStatus.NON_COMPLIANT,
                policy_title="Acme AI Terms",
                product_family="ai",
            ).model_dump(mode="json")
        ],
        "section_review_sections": [s.model_dump(mode="json") for s in sections],
        "compliance_stats": {},
    }
    settings = _ipc_settings(section_backup_require_trusted_decisive=True)
    selected, forced = _sections_for_legacy_compare(sections, state, settings)
    assert {s.section_id for s in selected} == {"15", "99"}
    assert forced == 1


def test_legacy_compare_flag_on_still_skips_trusted_core_nc():
    sections = [_section("15", "Limitation of Liability")]
    state = {
        "tenant_id": "tenant-a",
        "obligations": [
            {"obligation_id": "15-o0", "section_id": "15", "text": "Liability cap."},
        ],
        "obligation_findings": [
            _finding(
                section_id="15",
                status=ComplianceStatus.NON_COMPLIANT,
                policy_title="Customer Agreement",
                product_family="core",
            ).model_dump(mode="json")
        ],
        "section_review_sections": [s.model_dump(mode="json") for s in sections],
        "compliance_stats": {},
    }
    settings = _ipc_settings(section_backup_require_trusted_decisive=True)
    selected, forced = _sections_for_legacy_compare(sections, state, settings)
    assert selected == []
    assert forced == 0


def test_trusted_resolves_from_indexed_policy_when_metadata_sparse():
    """Real cutover path: findings often lack policy_title until late enrich."""
    doc_id = uuid4()
    finding = ComplianceFinding(
        finding_id="f-15",
        dimension_id="15:obl",
        dimension_label="Liability",
        status=ComplianceStatus.NON_COMPLIANT,
        severity=Severity.IMPORTANT,
        contract_section_id="15",
        policy_document_id=doc_id,
        rationale="test",
        metadata={},
    )
    assert not finding_is_trusted_decisive(
        finding,
        section_title="Limitation of Liability",
        policy_titles_by_doc={str(doc_id): "Acme AI Terms"},
        policy_family_by_doc={str(doc_id): "ai"},
    )
    assert finding_is_trusted_decisive(
        finding,
        section_title="Limitation of Liability",
        policy_titles_by_doc={str(doc_id): "Customer Agreement"},
        policy_family_by_doc={str(doc_id): "core"},
    )


def test_decisive_without_policy_identity_is_untrusted():
    finding = ComplianceFinding(
        finding_id="f-x",
        dimension_id="1:obl",
        dimension_label="X",
        status=ComplianceStatus.NON_COMPLIANT,
        severity=Severity.IMPORTANT,
        contract_section_id="1",
        rationale="test",
        metadata={},
    )
    assert not finding_is_trusted_decisive(finding, section_title="General")


def test_cutover_uses_indexed_policies_map_for_off_family_nc():
    doc_id = uuid4()
    sections = [_section("15", "Limitation of Liability")]
    state = {
        "tenant_id": "tenant-a",
        "obligations": [
            {"obligation_id": "15-o0", "section_id": "15", "text": "Liability cap."},
        ],
        "obligation_findings": [
            ComplianceFinding(
                finding_id="f-15",
                dimension_id="15:obl",
                dimension_label="Liability",
                status=ComplianceStatus.NON_COMPLIANT,
                severity=Severity.IMPORTANT,
                contract_section_id="15",
                policy_document_id=doc_id,
                rationale="off family",
                metadata={},
            ).model_dump(mode="json")
        ],
        "indexed_policies": [
            {
                "document_id": str(doc_id),
                "title": "Acme AI Terms",
                "metadata": {"product_family": "ai"},
            }
        ],
        "section_review_sections": [s.model_dump(mode="json") for s in sections],
        "compliance_stats": {},
    }
    settings = _ipc_settings(section_backup_require_trusted_decisive=True)
    selected, forced = _sections_for_legacy_compare(sections, state, settings)
    assert [s.section_id for s in selected] == ["15"]
    assert forced == 1
