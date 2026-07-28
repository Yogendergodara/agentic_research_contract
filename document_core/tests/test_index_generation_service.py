from __future__ import annotations

from document_core.services.index_fingerprint import build_index_fingerprint, fingerprint_hash
from document_core.services.index_generation import IndexGenerationError, IndexGenerationState


def test_index_generation_state_fields() -> None:
    fingerprint = build_index_fingerprint(index_generation=2)
    state = IndexGenerationState(
        tenant_id="t1",
        index_generation=2,
        state="ready",
        fingerprint=fingerprint,
        fingerprint_hash=fingerprint_hash(fingerprint),
        catalog_snapshot_hash="abc",
    )
    assert state.index_generation == 2
    assert state.state == "ready"
    assert state.fingerprint_hash


def test_index_generation_error_is_runtime() -> None:
    err = IndexGenerationError("boom")
    assert isinstance(err, RuntimeError)
