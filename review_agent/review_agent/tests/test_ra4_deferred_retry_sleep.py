"""RA-4: capped first cooldown before deferred compare retry."""

from __future__ import annotations

from uuid import uuid4

import pytest
from document_core.schemas.chunk import ChunkRole, DocumentKind, IndexedChunk, RetrievalHit
from document_core.schemas.compliance import ComplianceStatus, Severity

from review_agent.config import ReviewSettings
from review_agent.schemas.section_compare import SectionCompareItem
from review_agent.services.compare_failed_recovery import (
    apply_deferred_compare_failed_retry,
    deferred_retry_sleep_seconds,
)


def _section(section_id: str) -> IndexedChunk:
    return IndexedChunk(
        chunk_id=f"c-{section_id}",
        document_id=uuid4(),
        tenant_id="demo",
        kind=DocumentKind.CONTRACT,
        chunk_role=ChunkRole.PARENT,
        section_id=section_id,
        section_path=section_id,
        title=f"Section {section_id}",
        text="Contract text " * 10,
    )


def _hit() -> RetrievalHit:
    return RetrievalHit(
        parent_chunk=IndexedChunk(
            chunk_id="p1",
            document_id=uuid4(),
            tenant_id="demo",
            kind=DocumentKind.POLICY,
            chunk_role=ChunkRole.PARENT,
            section_id="p1",
            section_path="p1",
            title="Policy",
            text="Policy text",
        ),
        score=0.9,
    )


def test_deferred_retry_sleep_seconds_caps_first_attempt():
    assert deferred_retry_sleep_seconds(0, 20.0, backoff_multiplier=1.5) == 5.0
    assert deferred_retry_sleep_seconds(0, 3.0, backoff_multiplier=1.5) == 3.0


def test_deferred_retry_sleep_seconds_keeps_backoff_for_later_attempts():
    assert deferred_retry_sleep_seconds(1, 12.0, backoff_multiplier=1.5) == 18.0
    assert deferred_retry_sleep_seconds(2, 12.0, backoff_multiplier=1.5) == 27.0


def test_deferred_retry_sleep_seconds_none_when_delay_disabled():
    assert deferred_retry_sleep_seconds(0, 0.0, backoff_multiplier=1.5) is None


@pytest.mark.asyncio
async def test_apply_deferred_retry_sleeps_before_first_attempt(monkeypatch):
    section = _section("9")
    failed = SectionCompareItem(
        section_id="9",
        dimension_label="Data",
        status=ComplianceStatus.INSUFFICIENT_POLICY_CONTEXT,
        severity=Severity.INFO,
        rationale="Section compare failed: 429 rate limit",
    )
    recovered = SectionCompareItem(
        section_id="9",
        dimension_label="Data Protection",
        status=ComplianceStatus.COMPLIANT,
        severity=Severity.INFO,
        contract_quote="Data protected.",
        policy_quote="Policy requires protection.",
        rationale="Aligned.",
        confidence=0.9,
    )
    sleep_calls: list[float] = []
    invoke_calls = 0

    async def _record_sleep(delay: float) -> None:
        sleep_calls.append(delay)

    async def _fake_invoke(*_args, **_kwargs):
        nonlocal invoke_calls
        invoke_calls += 1
        return [recovered]

    monkeypatch.setattr(
        "review_agent.services.compare_failed_recovery.asyncio.sleep",
        _record_sleep,
    )
    monkeypatch.setattr(
        "review_agent.services.compare_failed_recovery.random.uniform",
        lambda _lo, _hi: 0.0,
    )

    cfg = ReviewSettings(
        compare_deferred_retry_enabled=True,
        compare_deferred_retry_delay_seconds=20.0,
        compare_deferred_retry_max_sections=8,
    )
    merged, _warnings, stats = await apply_deferred_compare_failed_retry(
        [failed],
        [section],
        {"9": [_hit()]},
        contract_type="msa",
        memory_context="",
        extra_context_by_section=None,
        cfg=cfg,
        playbook_hints_by_document=None,
        categories_by_section=None,
        invoke_single_section_compare=_fake_invoke,
    )
    assert stats["compare_deferred_retry_recovered"] == 1
    assert len(sleep_calls) == 1
    assert sleep_calls[0] == 5.0
    assert invoke_calls == 1
    assert merged[0].status == ComplianceStatus.COMPLIANT
