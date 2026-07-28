"""Phase A SYNC-1: governed manifest dual-API tests."""

from __future__ import annotations

from datetime import date

import pytest

from document_core.schemas.policy_sync import PolicySyncInput, SyncPoliciesRequest
from document_core.schemas.policy_sync_manifest import (
    PolicySyncManifest,
    compute_source_checksum,
    validate_manifest_checksum,
)
from document_core.services.policy_sync import enforce_sync_manifest_policy, sync_policies


def _manifest(**updates) -> PolicySyncManifest:
    text = updates.pop("text", "Vendor liability shall not exceed one million dollars.")
    values = {
        "policy_ref": "eval-liability",
        "title": "Liability Cap Policy",
        "text": text,
        "provenance": "fixture://eval-liability",
        "source_checksum": compute_source_checksum(text),
        "approved_by": "engineering-test",
        "approved_date": date(2026, 7, 20),
        "ingest_path": "fixture",
        "golden_clauses": ["liability shall not exceed"],
        "corpus_version": "phase-a-test-v1",
    }
    values.update(updates)
    return PolicySyncManifest(**values)


def test_manifest_requires_golden_clause() -> None:
    with pytest.raises(ValueError, match="golden_clauses"):
        PolicySyncManifest(
            policy_ref="x",
            title="T",
            text="body",
            provenance="p",
            source_checksum=compute_source_checksum("body"),
            approved_by="a",
            approved_date=date(2026, 7, 20),
            ingest_path="fixture",
            golden_clauses=[],
            corpus_version="v1",
        )


def test_checksum_mismatch_rejected() -> None:
    manifest = _manifest(source_checksum="0" * 64)
    with pytest.raises(ValueError, match="checksum mismatch"):
        validate_manifest_checksum(manifest, strict=True)


def test_require_manifest_rejects_bare_policies() -> None:
    request = SyncPoliciesRequest(
        tenant_id="governed-tenant",
        policies=[
            PolicySyncInput(title="Bare", text="Some policy text about liability caps.")
        ],
        require_manifest=True,
        activate=False,
    )
    with pytest.raises(ValueError, match="lack manifests"):
        enforce_sync_manifest_policy(request)


def test_legacy_bare_sync_still_allowed() -> None:
    request = SyncPoliciesRequest(
        tenant_id="legacy-tenant",
        policies=[
            PolicySyncInput(title="Bare", text="Some policy text about liability caps.")
        ],
        require_manifest=False,
        activate=False,
    )
    enforce_sync_manifest_policy(request)


def test_manifests_entrypoint_builds_policies() -> None:
    request = SyncPoliciesRequest(
        tenant_id="governed-tenant",
        manifests=[_manifest()],
        require_manifest=True,
        activate=False,
    )
    assert len(request.policies) == 1
    assert request.policies[0].manifest is not None
    enforce_sync_manifest_policy(request)


@pytest.mark.asyncio
async def test_sync_with_manifest_persists_governed_metadata(store) -> None:
    manifest = _manifest()
    response = await sync_policies(
        SyncPoliciesRequest(
            tenant_id="governed-tenant",
            manifests=[manifest],
            require_manifest=True,
            activate=False,
            source="phase-a-test",
        ),
        store=store,
    )
    assert response.policies[0].governed is True
    assert response.policies[0].corpus_version == "phase-a-test-v1"
    assert response.preflight.require_manifest is True
    assert response.preflight.governed_policy_count == 1
