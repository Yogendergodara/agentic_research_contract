"""Deferred serial retry for section compare rate-limit / transient failures (Phase SC)."""

from __future__ import annotations

import asyncio
import logging
import random
from typing import TYPE_CHECKING

from document_core.schemas.chunk import IndexedChunk, RetrievalHit
from document_core.schemas.compliance import ComplianceStatus
from review_agent.config import ReviewSettings
from review_agent.resilience.failure_policy import classify_llm_failure, FailureClass
from review_agent.schemas.section_compare import SectionCompareItem

if TYPE_CHECKING:
    from review_agent.services.playbook_context import PlaybookHints

logger = logging.getLogger(__name__)

_COMPARE_FAIL_PREFIX = "Section compare failed:"
_FIRST_DEFERRED_RETRY_DELAY_CAP_SECONDS = 5.0


def deferred_retry_sleep_seconds(
    index: int,
    delay_base: float,
    *,
    backoff_multiplier: float,
) -> float | None:
    """RA-4: short capped cooldown before first retry; existing backoff for later retries."""
    if delay_base <= 0:
        return None
    backoff = max(1.0, backoff_multiplier)
    if index == 0:
        return min(delay_base, _FIRST_DEFERRED_RETRY_DELAY_CAP_SECONDS)
    return delay_base * (backoff ** index)


def is_compare_failure_item(item: SectionCompareItem) -> bool:
    return bool((item.rationale or "").startswith(_COMPARE_FAIL_PREFIX))


def is_deferred_retry_candidate(
    item: SectionCompareItem,
    *,
    hits_by_section: dict[str, list[RetrievalHit]],
    rate_limited_only: bool,
) -> bool:
    if not is_compare_failure_item(item):
        return False
    sid = item.section_id
    if not hits_by_section.get(sid):
        return False
    if not rate_limited_only:
        return True
    reason = item.rationale or ""
    lower = reason.lower()
    if "429" in lower or "rate limit" in lower or "rate_limited" in lower:
        return True
    failure_class = classify_llm_failure(reason.removeprefix(_COMPARE_FAIL_PREFIX).strip())
    return failure_class in (FailureClass.QUOTA, FailureClass.NETWORK)


async def apply_deferred_compare_failed_retry(
    items: list[SectionCompareItem],
    sections: list[IndexedChunk],
    hits_by_section: dict[str, list[RetrievalHit]],
    *,
    contract_type: str | None,
    memory_context: str,
    extra_context_by_section: dict[str, str] | None,
    cfg: ReviewSettings,
    playbook_hints_by_document: dict[str, PlaybookHints] | None,
    categories_by_section: dict[str, list[str]] | None,
    invoke_single_section_compare,
) -> tuple[list[SectionCompareItem], list[str], dict[str, int]]:
    """Replace rate-limited failure items with serial retry results after cooldown."""
    if not cfg.compare_deferred_retry_enabled:
        return items, [], {}

    sections_by_id = {s.section_id: s for s in sections}
    candidate_sids: list[str] = []
    seen: set[str] = set()
    for item in items:
        if item.section_id in seen:
            continue
        if not is_deferred_retry_candidate(
            item,
            hits_by_section=hits_by_section,
            rate_limited_only=cfg.compare_deferred_retry_rate_limited_only,
        ):
            continue
        if item.section_id not in sections_by_id:
            continue
        seen.add(item.section_id)
        candidate_sids.append(item.section_id)

    if not candidate_sids:
        return items, [], {"compare_deferred_retry_candidates": 0}

    max_sections = max(0, cfg.compare_deferred_retry_max_sections)
    to_retry = candidate_sids[:max_sections]
    capped = max(0, len(candidate_sids) - len(to_retry))

    warnings: list[str] = []
    recovered_by_section: dict[str, list[SectionCompareItem]] = {}
    attempted = 0
    succeeded = 0
    failed = 0

    delay_base = cfg.compare_deferred_retry_delay_seconds
    backoff = cfg.compare_deferred_retry_backoff_multiplier
    for index, sid in enumerate(to_retry):
        delay = deferred_retry_sleep_seconds(
            index,
            delay_base,
            backoff_multiplier=backoff,
        )
        if delay is not None and delay > 0:
            jitter = random.uniform(0, 0.3 * delay)
            await asyncio.sleep(delay + jitter)
        section = sections_by_id[sid]
        single_hits = {sid: hits_by_section.get(sid, [])}
        single_ctx = ""
        if extra_context_by_section and sid in extra_context_by_section:
            single_ctx = extra_context_by_section[sid]
        attempted += 1
        try:
            recovered = await invoke_single_section_compare(
                section,
                single_hits,
                contract_type=contract_type,
                memory_context=memory_context,
                single_ctx=single_ctx,
                extra_context_by_section=extra_context_by_section,
                cfg=cfg,
                playbook_hints_by_document=playbook_hints_by_document,
                categories_by_section=categories_by_section,
            )
            if recovered and not any(is_compare_failure_item(i) for i in recovered):
                recovered_by_section[sid] = recovered
                succeeded += 1
            else:
                failed += 1
        except Exception as exc:  # noqa: BLE001
            failed += 1
            logger.warning("deferred compare retry failed for %s: %s", sid, exc)

    if succeeded:
        warnings.append(
            f"deferred compare retry recovered {succeeded} section(s) "
            f"({attempted} attempted, {failed} still failed)."
        )
    if capped:
        warnings.append(
            f"deferred compare retry capped at {max_sections} section(s) ({capped} omitted)."
        )

    if not recovered_by_section:
        stats = {
            "compare_deferred_retry_candidates": len(candidate_sids),
            "compare_deferred_retry_attempted": attempted,
            "compare_deferred_retry_recovered": 0,
            "compare_deferred_retry_failed": failed,
            "compare_deferred_retry_capped": capped,
        }
        return items, warnings, stats

    merged: list[SectionCompareItem] = []
    replaced: set[str] = set()
    for item in items:
        sid = item.section_id
        if sid in recovered_by_section and is_compare_failure_item(item):
            if sid not in replaced:
                merged.extend(recovered_by_section[sid])
                replaced.add(sid)
            continue
        merged.append(item)

    stats = {
        "compare_deferred_retry_candidates": len(candidate_sids),
        "compare_deferred_retry_attempted": attempted,
        "compare_deferred_retry_recovered": succeeded,
        "compare_deferred_retry_failed": failed,
        "compare_deferred_retry_capped": capped,
    }
    return merged, warnings, stats
