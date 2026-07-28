"""Section-first LLM compliance compare (production pipeline)."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from document_core.schemas.chunk import IndexedChunk, RetrievalHit
from document_core.schemas.compliance import ComplianceStatus, Severity
from review_agent.config import ReviewSettings, get_settings
from review_agent.errors import FatalPipelineError, LLMUnavailableError
from review_agent.models.llm_gateway import get_review_model, invoke_structured
from review_agent.schemas.compliance_llm import ComplianceLLMResult
from review_agent.schemas.section_compare import BatchSectionCompareLLMResult, SectionCompareItem
from review_agent.services.async_limits import gather_limited
from review_agent.services.compare_failure_status import classify_compare_failure
from review_agent.resilience.failure_policy import (
    get_current_review_posture,
    is_rate_limited,
    note_batch_llm_failure,
    should_batch_single_retry,
)
from review_agent.services.compare_hit_selection import filter_hits_for_compare
from review_agent.services.playbook_context import PlaybookHints, format_playbook_hint_block, hints_from_chunk_metadata
from review_agent.services.quote_validate import (
    populate_bound_policy_quote,
    truncate_section,
    validate_and_normalize_quotes,
)
from review_agent.services.token_budget import (
    compare_batch_split_stats,
    effective_compare_max_tokens,
    max_batch_estimated_tokens,
    split_batch_by_token_budget,
)

logger = logging.getLogger(__name__)

def _load_prompt_template(settings: ReviewSettings | None = None) -> tuple[str, str]:
    from review_agent.services.compare_prompt_loader import section_compare_prompt_path

    path = section_compare_prompt_path(settings)
    raw = path.read_text(encoding="utf-8")
    if "## SYSTEM" not in raw or "## USER" not in raw:
        raise ValueError(f"{path.name} must contain ## SYSTEM and ## USER")
    _, system_block = raw.split("## SYSTEM", 1)
    system_text, user_block = system_block.split("## USER", 1)
    return system_text.strip(), user_block.strip()


def _hit_lookup(hits_by_section: dict[str, list[RetrievalHit]]) -> dict[str, RetrievalHit]:
    lookup: dict[str, RetrievalHit] = {}
    for sid, hits in hits_by_section.items():
        for hit in hits:
            parent = hit.parent_chunk
            lookup[f"{sid}:{parent.document_id}:{parent.section_id}"] = hit
            lookup[f"{sid}::{parent.section_id}"] = hit
            lookup[f"{sid}:{parent.document_id}:"] = hit
    return lookup


def _resolve_policy_text(
    item: SectionCompareItem,
    *,
    hits_by_section: dict[str, list[RetrievalHit]],
    hit_lookup: dict[str, RetrievalHit],
) -> str:
    """Exact bound section text only — no cross-key silent fallback beyond lookup (R10)."""
    policy_key = f"{item.section_id}:{item.policy_document_id}:{item.policy_section_id}"
    hit = hit_lookup.get(policy_key)
    if hit is None and item.policy_section_id:
        hit = hit_lookup.get(f"{item.section_id}::{item.policy_section_id}")
    if hit is None and item.policy_document_id and item.policy_section_id:
        # Require both doc and section — do not use doc-only key (that was soft wrong-id).
        for candidate in hits_by_section.get(item.section_id) or []:
            parent = candidate.parent_chunk
            if str(parent.document_id) != item.policy_document_id:
                continue
            if parent.section_id != item.policy_section_id:
                continue
            return parent.text or ""
        return ""
    if hit is None:
        return ""
    return hit.parent_chunk.text or ""


def _maybe_resolve_policy_section_from_hits(
    item: SectionCompareItem,
    *,
    hits_by_section: dict[str, list[RetrievalHit]],
    enabled: bool,
    min_quote_chars: int,
) -> SectionCompareItem:
    """R10 Slice-1: canonicalize policy_section_id using section hits only."""
    if not enabled:
        return item
    doc_id = (item.policy_document_id or "").strip()
    if not doc_id:
        return item
    from review_agent.services.section_binding import resolve_section_from_hits

    hits = hits_by_section.get(item.section_id) or []
    result = resolve_section_from_hits(
        document_id=doc_id,
        section_id=item.policy_section_id or "",
        quote=item.policy_quote or "",
        hits=hits,
        min_quote_chars=min_quote_chars,
    )
    if not result.ok or result.reason == "exact":
        return item
    if result.section_id and result.section_id != (item.policy_section_id or "").strip():
        return item.model_copy(update={"policy_section_id": result.section_id})
    return item


def _resolve_bound_policy_text(
    item: SectionCompareItem,
    *,
    hits_by_section: dict[str, list[RetrievalHit]],
) -> str:
    """G2c: haystack only from the exact bound policy section (no fallback)."""
    if not (item.policy_document_id or "").strip() or not (item.policy_section_id or "").strip():
        return ""
    for candidate in hits_by_section.get(item.section_id) or []:
        parent = candidate.parent_chunk
        if str(parent.document_id) != item.policy_document_id:
            continue
        if parent.section_id != item.policy_section_id:
            continue
        return parent.text or ""
    return ""


def _backfill_policy_ids(
    item: SectionCompareItem,
    *,
    hits_by_section: dict[str, list[RetrievalHit]],
    quote_bind_enabled: bool = False,
    min_quote_chars: int = 12,
) -> SectionCompareItem:
    if item.policy_document_id:
        return item
    hits = hits_by_section.get(item.section_id) or []
    if not hits:
        return item
    if item.policy_section_id:
        for hit in hits:
            if hit.parent_chunk.section_id == item.policy_section_id:
                return item.model_copy(
                    update={"policy_document_id": str(hit.parent_chunk.document_id)}
                )
    if len(hits) == 1:
        return item.model_copy(
            update={
                "policy_document_id": str(hits[0].parent_chunk.document_id),
                "policy_section_id": hits[0].parent_chunk.section_id,
            }
        )
    # Step A: playbook-style policy_section_id (e.g. pol_liability) never equals
    # indexed section ids — bind only when policy_quote uniquely matches one hit.
    if quote_bind_enabled and (item.policy_quote or "").strip():
        from review_agent.services.section_binding import unique_policy_doc_from_quote_hits

        bound = unique_policy_doc_from_quote_hits(
            quote=item.policy_quote or "",
            hits=hits,
            min_quote_chars=min_quote_chars,
        )
        if bound.ok:
            return item.model_copy(
                update={
                    "policy_document_id": bound.document_id,
                    "policy_section_id": bound.section_id,
                }
            )
    return item


def _hit_categories(hit: RetrievalHit) -> list[str]:
    raw = (hit.parent_chunk.metadata or {}).get("categories")
    if isinstance(raw, list):
        from document_core.schemas.taxonomy import normalize_categories

        return normalize_categories([str(c) for c in raw])
    return []


def _playbook_compare_cap(cfg: ReviewSettings) -> int | None:
    cap = cfg.playbook_compare_max_chars
    return cap if cap > 0 else None


def _format_sections_block(
    sections: list[IndexedChunk],
    hits_by_section: dict[str, list[RetrievalHit]],
    *,
    max_section_chars: int,
    playbook_hints_by_document: dict[str, PlaybookHints] | None = None,
    enrich_playbook: bool = True,
    categories_by_section: dict[str, list[str]] | None = None,
    extra_context_by_section: dict[str, str] | None = None,
    playbook_compare_max_chars: int | None = None,
) -> tuple[str, list[str]]:
    blocks: list[str] = []
    truncated_ids: list[str] = []
    hints_map = playbook_hints_by_document or {}
    cats_map = categories_by_section or {}
    ctx_map = extra_context_by_section or {}
    for section in sections:
        body = section.text or ""
        if len(body.strip()) > max_section_chars:
            truncated_ids.append(section.section_id)
        blocks.append(f"### Contract section: {section.section_id} — {section.title}")
        section_cats = cats_map.get(section.section_id)
        if section_cats:
            blocks.append(f"- **Section categories:** {', '.join(section_cats)}")
        section_extra = (ctx_map.get(section.section_id) or "").strip()
        if section_extra:
            blocks.append(section_extra)
        blocks.append(f"```\n{truncate_section(body, max_section_chars)}\n```")
        policy_hits = hits_by_section.get(section.section_id) or []
        if not policy_hits:
            blocks.append("- **Policies:** [none retrieved]")
            continue
        for idx, hit in enumerate(policy_hits, start=1):
            parent = hit.parent_chunk
            ptext = parent.text or ""
            if len(ptext.strip()) > max_section_chars:
                truncated_ids.append(section.section_id)
            header = (
                f"- **Policy {idx}** doc={parent.document_id} section={parent.section_id} "
                f"title={parent.title}"
            )
            blocks.append(header)
            hit_cats = _hit_categories(hit)
            if hit_cats:
                blocks.append(f"- **Policy categories:** {', '.join(hit_cats)}")
            hint_block = ""
            if enrich_playbook:
                hints = hints_map.get(str(parent.document_id))
                if hints is None:
                    hints = hints_from_chunk_metadata(parent.metadata)
                hint_block = format_playbook_hint_block(
                    hints,
                    compare_max_chars=playbook_compare_max_chars,
                )
            if hint_block:
                blocks.append(hint_block)
            blocks.append(f"```\n{truncate_section(ptext, max_section_chars)}\n```")
    return "\n\n".join(blocks), truncated_ids


def _failure_items(
    sections: list[IndexedChunk],
    *,
    reason: str,
    hits_by_section: dict[str, list[RetrievalHit]] | None = None,
    transient_inconclusive: bool = True,
    obligation_section_cutover_mode: str = "skip",
    llm_review_posture: str | None = None,
) -> list[SectionCompareItem]:
    hits_map = hits_by_section or {}
    posture = llm_review_posture or get_current_review_posture().value
    return [
        SectionCompareItem(
            section_id=section.section_id,
            dimension_label=section.title or section.section_id,
            status=classify_compare_failure(
                reason,
                has_policy_evidence=bool(hits_map.get(section.section_id)),
                transient_inconclusive=transient_inconclusive,
                obligation_section_cutover_mode=obligation_section_cutover_mode,
                llm_review_posture=posture,
            ),
            severity=Severity.INFO,
            rationale=f"Section compare failed: {reason}"[:2000],
        )
        for section in sections
    ]


def _selection_empty_ipc_item(section: IndexedChunk, hit_count: int) -> SectionCompareItem:
    return SectionCompareItem(
        section_id=section.section_id,
        dimension_label=section.title or section.section_id,
        status=ComplianceStatus.INSUFFICIENT_POLICY_CONTEXT,
        severity=Severity.INFO,
        contract_quote="",
        policy_quote="",
        rationale=(
            "Policy hits were retrieved but none passed compare hit selection "
            f"(category_aligned, hits={hit_count}). Compare skipped to avoid false gaps."
        ),
        confidence=0.85,
    )


def _normalize_item_quotes(
    item: SectionCompareItem,
    *,
    section_text: str,
    policy_text: str,
    quote_stats: dict[str, int] | None = None,
    anchor_enabled: bool = True,
    preserve_non_compliant_on_quote_fail: bool = False,
) -> SectionCompareItem:
    adapted = ComplianceLLMResult(
        status=item.status,
        severity=item.severity,
        contract_quote=item.contract_quote,
        policy_quote=item.policy_quote,
        rationale=item.rationale,
        confidence=item.confidence,
    )
    normalized = validate_and_normalize_quotes(
        adapted,
        contract_text=section_text,
        policy_text=policy_text,
        quote_stats=quote_stats,
        anchor_enabled=anchor_enabled,
        preserve_non_compliant_on_quote_fail=preserve_non_compliant_on_quote_fail,
    )
    return item.model_copy(
        update={
            "status": normalized.status,
            "severity": normalized.severity,
            "contract_quote": normalized.contract_quote,
            "policy_quote": normalized.policy_quote,
            "rationale": normalized.rationale,
            "confidence": normalized.confidence,
        }
    )


def _postprocess_compare_items(
    items: list[SectionCompareItem],
    sections: list[IndexedChunk],
    hits_by_section: dict[str, list[RetrievalHit]],
    *,
    quote_stats: dict[str, int] | None = None,
    anchor_enabled: bool = True,
    preserve_non_compliant_on_quote_fail: bool = False,
    warnings: list[str] | None = None,
    min_policy_quote_chars: int = 12,
    resolve_compare_enabled: bool = True,
    policy_quote_backfill_from_hit: bool = False,
    policy_document_id_backfill_from_hit: bool = False,
) -> list[SectionCompareItem]:
    section_text_by_id = {s.section_id: s.text or "" for s in sections}
    batch_section_ids = set(section_text_by_id)
    hit_lookup = _hit_lookup(hits_by_section)
    normalized: list[SectionCompareItem] = []

    for item in items:
        item = _backfill_policy_ids(
            item,
            hits_by_section=hits_by_section,
            quote_bind_enabled=policy_document_id_backfill_from_hit,
            min_quote_chars=min_policy_quote_chars,
        )
        item = _maybe_resolve_policy_section_from_hits(
            item,
            hits_by_section=hits_by_section,
            enabled=resolve_compare_enabled,
            min_quote_chars=min_policy_quote_chars,
        )
        if item.section_id not in batch_section_ids:
            if warnings is not None:
                warnings.append(
                    f"section compare dropped unknown section_id {item.section_id!r}"
                )
            continue
        section_text = section_text_by_id.get(item.section_id, "")
        policy_text = _resolve_policy_text(
            item,
            hits_by_section=hits_by_section,
            hit_lookup=hit_lookup,
        )
        if item.status in (ComplianceStatus.COMPLIANT, ComplianceStatus.NON_COMPLIANT) and section_text:
            item = _normalize_item_quotes(
                item,
                section_text=section_text,
                policy_text=policy_text,
                quote_stats=quote_stats,
                anchor_enabled=anchor_enabled,
                preserve_non_compliant_on_quote_fail=preserve_non_compliant_on_quote_fail,
            )
            before_pq = (item.policy_quote or "").strip()
            pop = populate_bound_policy_quote(
                status=item.status,
                policy_quote=item.policy_quote,
                policy_document_id=item.policy_document_id,
                policy_section_id=item.policy_section_id,
                bound_policy_text=_resolve_bound_policy_text(
                    item, hits_by_section=hits_by_section
                ),
                claim_text=f"{section_text}\n{item.rationale or ''}",
                min_chars=min_policy_quote_chars,
            )
            if (
                not pop.populated
                and policy_quote_backfill_from_hit
                and pop.skip_reason == "low_overlap"
            ):
                pop = populate_bound_policy_quote(
                    status=item.status,
                    policy_quote=item.policy_quote,
                    policy_document_id=item.policy_document_id,
                    policy_section_id=item.policy_section_id,
                    bound_policy_text=_resolve_bound_policy_text(
                        item, hits_by_section=hits_by_section
                    ),
                    claim_text=f"{section_text}\n{item.rationale or ''}",
                    min_chars=min_policy_quote_chars,
                    min_token_overlap=1,
                )
            if pop.populated:
                item = item.model_copy(
                    update={
                        "policy_quote": pop.quote,
                        "policy_quote_populated": True,
                        "policy_populate_skip_reason": None,
                    }
                )
                if quote_stats is not None:
                    quote_stats["policy_populate_attempt"] = (
                        quote_stats.get("policy_populate_attempt", 0) + 1
                    )
                    quote_stats["policy_populate_success"] = (
                        quote_stats.get("policy_populate_success", 0) + 1
                    )
            elif (
                len(before_pq) < min_policy_quote_chars
                and pop.skip_reason
                and pop.skip_reason not in ("already_sufficient", "status")
            ):
                item = item.model_copy(
                    update={"policy_populate_skip_reason": pop.skip_reason}
                )
                if quote_stats is not None:
                    quote_stats["policy_populate_attempt"] = (
                        quote_stats.get("policy_populate_attempt", 0) + 1
                    )
                    if pop.skip_reason == "low_overlap":
                        quote_stats["policy_populate_skipped_low_overlap"] = (
                            quote_stats.get("policy_populate_skipped_low_overlap", 0) + 1
                        )
        if not item.dimension_label:
            item = item.model_copy(update={"dimension_label": item.section_id})
        normalized.append(item)
    return normalized


async def _invoke_compare_batch(
    sections: list[IndexedChunk],
    hits_by_section: dict[str, list[RetrievalHit]],
    *,
    contract_type: str | None,
    memory_context: str,
    extra_user_context: str,
    extra_context_by_section: dict[str, str] | None = None,
    cfg: ReviewSettings,
    playbook_hints_by_document: dict[str, PlaybookHints] | None,
    categories_by_section: dict[str, list[str]] | None = None,
) -> BatchSectionCompareLLMResult:
    max_chars = cfg.section_compare_max_section_chars
    playbook_cap = _playbook_compare_cap(cfg)
    system_tpl, user_tpl = _load_prompt_template(cfg)
    sections_block, _truncated_ids = _format_sections_block(
        sections,
        hits_by_section,
        max_section_chars=max_chars,
        playbook_hints_by_document=playbook_hints_by_document,
        enrich_playbook=cfg.playbook_enrich_compare,
        categories_by_section=categories_by_section,
        extra_context_by_section=extra_context_by_section,
        playbook_compare_max_chars=playbook_cap,
    )

    memory_block = ""
    if memory_context.strip():
        memory_block = f"\n\nPrior review context:\n{memory_context.strip()[:4000]}\n"

    user = user_tpl.format(
        contract_type=(contract_type or "unknown").strip() or "unknown",
        sections_block=sections_block + memory_block,
    )
    if extra_user_context.strip():
        user += "\n\n" + extra_user_context.strip()
    model = get_review_model(
        temperature=cfg.compliance_llm_temperature,
        max_tokens=cfg.compliance_llm_max_tokens,
    )
    return await invoke_structured(
        model,
        BatchSectionCompareLLMResult,
        system=system_tpl,
        user=user,
    )


async def _invoke_single_section_compare_with_rate_retry(
    section: IndexedChunk,
    single_hits: dict[str, list[RetrievalHit]],
    *,
    contract_type: str | None,
    memory_context: str,
    single_ctx: str,
    extra_context_by_section: dict[str, str] | None,
    cfg: ReviewSettings,
    playbook_hints_by_document: dict[str, PlaybookHints] | None,
    categories_by_section: dict[str, list[str]] | None,
) -> list[SectionCompareItem]:
    """Single-section compare with optional cooldown retries on rate limit."""
    sid = section.section_id
    max_retries = (
        cfg.compare_rate_limit_retry_max_per_section
        if cfg.compare_rate_limit_retry_enabled
        else 0
    )
    delay = cfg.compare_rate_limit_retry_delay_seconds
    last_exc: Exception | None = None
    for attempt in range(max_retries + 1):
        try:
            single_result = await _invoke_compare_batch(
                [section],
                single_hits,
                contract_type=contract_type,
                memory_context=memory_context,
                extra_user_context=single_ctx,
                extra_context_by_section=(
                    {sid: extra_context_by_section[sid]}
                    if extra_context_by_section and sid in extra_context_by_section
                    else None
                ),
                cfg=cfg,
                playbook_hints_by_document=playbook_hints_by_document,
                categories_by_section=categories_by_section,
            )
            return list(single_result.items)
        except FatalPipelineError:
            raise
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            if (
                cfg.compare_rate_limit_retry_enabled
                and is_rate_limited(exc)
                and attempt < max_retries
            ):
                logger.info(
                    "section compare rate limited for %s; sleeping %.1fs before retry %s/%s",
                    sid,
                    delay,
                    attempt + 1,
                    max_retries,
                )
                await asyncio.sleep(delay)
                continue
            raise
    if last_exc is not None:
        raise last_exc
    return []


async def _finish_compare_batch(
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
    warnings: list[str],
    extra_stats: dict[str, int] | None = None,
) -> tuple[list[SectionCompareItem], list[str]]:
    from review_agent.services.compare_failed_recovery import apply_deferred_compare_failed_retry

    finished, defer_warnings, defer_stats = await apply_deferred_compare_failed_retry(
        items,
        sections,
        hits_by_section,
        contract_type=contract_type,
        memory_context=memory_context,
        extra_context_by_section=extra_context_by_section,
        cfg=cfg,
        playbook_hints_by_document=playbook_hints_by_document,
        categories_by_section=categories_by_section,
        invoke_single_section_compare=_invoke_single_section_compare_with_rate_retry,
    )
    warnings.extend(defer_warnings)
    if extra_stats is not None:
        for key, value in defer_stats.items():
            if isinstance(value, int):
                extra_stats[key] = int(extra_stats.get(key, 0)) + value
            else:
                extra_stats[key] = value
    return finished, warnings


async def compare_section_batch(
    sections: list[IndexedChunk],
    hits_by_section: dict[str, list[RetrievalHit]],
    *,
    contract_type: str | None = None,
    memory_context: str = "",
    extra_user_context: str = "",
    extra_context_by_section: dict[str, str] | None = None,
    settings: ReviewSettings | None = None,
    playbook_hints_by_document: dict[str, PlaybookHints] | None = None,
    quote_stats: dict[str, int] | None = None,
    related_by_section: dict | None = None,
    categories_by_section: dict[str, list[str]] | None = None,
    extra_stats: dict[str, int] | None = None,
) -> tuple[list[SectionCompareItem], list[str]]:
    cfg = settings or get_settings()
    if not sections:
        return [], []

    related_context = extra_user_context
    if related_by_section:
        from review_agent.services.section_cross_reference import format_compare_related_block

        batch_bundles = {
            s.section_id: related_by_section[s.section_id]
            for s in sections
            if s.section_id in related_by_section
        }
        block = format_compare_related_block(
            batch_bundles,
            max_total_chars=cfg.section_compare_context_max_chars,
        )
        if block:
            related_context = f"{related_context}\n\n{block}".strip() if related_context else block

    warnings: list[str] = []
    max_chars = cfg.section_compare_max_section_chars
    playbook_cap = _playbook_compare_cap(cfg)
    _, truncated_ids = _format_sections_block(
        sections,
        hits_by_section,
        max_section_chars=max_chars,
        playbook_hints_by_document=playbook_hints_by_document,
        enrich_playbook=cfg.playbook_enrich_compare,
        categories_by_section=categories_by_section,
        extra_context_by_section=extra_context_by_section,
        playbook_compare_max_chars=playbook_cap,
    )
    if truncated_ids:
        unique = sorted(set(truncated_ids))
        warnings.append(
            f"section compare truncated at {max_chars} chars for: {', '.join(unique)}"
        )

    try:
        result = await _invoke_compare_batch(
            sections,
            hits_by_section,
            contract_type=contract_type,
            memory_context=memory_context,
            extra_user_context=related_context,
            extra_context_by_section=extra_context_by_section,
            cfg=cfg,
            playbook_hints_by_document=playbook_hints_by_document,
            categories_by_section=categories_by_section,
        )
    except FatalPipelineError:
        raise
    except LLMUnavailableError as exc:
        logger.warning("section compare LLM unavailable: %s", exc)
        failure = _failure_items(
            sections,
            reason=str(exc),
            hits_by_section=hits_by_section,
            transient_inconclusive=cfg.compare_failure_transient_inconclusive,
            obligation_section_cutover_mode=cfg.obligation_section_cutover_mode,
        )
        return await _finish_compare_batch(
            failure,
            sections,
            hits_by_section,
            contract_type=contract_type,
            memory_context=memory_context,
            extra_context_by_section=extra_context_by_section,
            cfg=cfg,
            playbook_hints_by_document=playbook_hints_by_document,
            categories_by_section=categories_by_section,
            warnings=warnings,
            extra_stats=extra_stats,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("section compare LLM failed: %s", exc)
        note_batch_llm_failure()
        if should_batch_single_retry(
            exc,
            batch_len=len(sections),
            batch_retry_enabled=cfg.compare_batch_retry_single,
            posture_enabled=cfg.llm_review_posture_enabled,
            stage="section_compare",
        ):
            retry_items: list[SectionCompareItem] = []
            for section in sections:
                sid = section.section_id
                single_hits = {sid: hits_by_section.get(sid, [])}
                single_ctx = related_context
                if extra_context_by_section and sid in extra_context_by_section:
                    single_ctx = extra_context_by_section[sid]
                try:
                    retry_items.extend(
                        await _invoke_single_section_compare_with_rate_retry(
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
                    )
                except FatalPipelineError:
                    raise
                except Exception as single_exc:  # noqa: BLE001
                    logger.warning(
                        "section compare single retry failed for %s: %s",
                        sid,
                        single_exc,
                    )
                    retry_items.extend(
                        _failure_items(
                            [section],
                            reason=str(single_exc),
                            hits_by_section=single_hits,
                            transient_inconclusive=cfg.compare_failure_transient_inconclusive,
                            obligation_section_cutover_mode=cfg.obligation_section_cutover_mode,
                        )
                    )
            normalized = _postprocess_compare_items(
                retry_items,
                sections,
                hits_by_section,
                quote_stats=quote_stats,
                anchor_enabled=cfg.compare_quote_anchor_enabled,
                preserve_non_compliant_on_quote_fail=(
                    cfg.grounding_downgrade_mode == "keep_status_flag"
                ),
                warnings=warnings,
                min_policy_quote_chars=cfg.verdict_min_policy_quote_chars,
                resolve_compare_enabled=cfg.grounding_section_resolve_compare_enabled,
                policy_quote_backfill_from_hit=cfg.grounding_policy_quote_backfill_from_hit,
                policy_document_id_backfill_from_hit=(
                    cfg.grounding_policy_document_id_backfill_from_hit
                ),
            )
            return await _finish_compare_batch(
                normalized,
                sections,
                hits_by_section,
                contract_type=contract_type,
                memory_context=memory_context,
                extra_context_by_section=extra_context_by_section,
                cfg=cfg,
                playbook_hints_by_document=playbook_hints_by_document,
                categories_by_section=categories_by_section,
                warnings=warnings,
                extra_stats=extra_stats,
            )
        failure = _failure_items(
            sections,
            reason=str(exc),
            hits_by_section=hits_by_section,
            transient_inconclusive=cfg.compare_failure_transient_inconclusive,
            obligation_section_cutover_mode=cfg.obligation_section_cutover_mode,
        )
        return await _finish_compare_batch(
            failure,
            sections,
            hits_by_section,
            contract_type=contract_type,
            memory_context=memory_context,
            extra_context_by_section=extra_context_by_section,
            cfg=cfg,
            playbook_hints_by_document=playbook_hints_by_document,
            categories_by_section=categories_by_section,
            warnings=warnings,
            extra_stats=extra_stats,
        )

    normalized = _postprocess_compare_items(
        result.items,
        sections,
        hits_by_section,
        quote_stats=quote_stats,
        anchor_enabled=cfg.compare_quote_anchor_enabled,
        preserve_non_compliant_on_quote_fail=(
            cfg.grounding_downgrade_mode == "keep_status_flag"
        ),
        warnings=warnings,
        min_policy_quote_chars=cfg.verdict_min_policy_quote_chars,
        resolve_compare_enabled=cfg.grounding_section_resolve_compare_enabled,
        policy_quote_backfill_from_hit=cfg.grounding_policy_quote_backfill_from_hit,
        policy_document_id_backfill_from_hit=(
            cfg.grounding_policy_document_id_backfill_from_hit
        ),
    )
    return await _finish_compare_batch(
        normalized,
        sections,
        hits_by_section,
        contract_type=contract_type,
        memory_context=memory_context,
        extra_context_by_section=extra_context_by_section,
        cfg=cfg,
        playbook_hints_by_document=playbook_hints_by_document,
        categories_by_section=categories_by_section,
        warnings=warnings,
        extra_stats=extra_stats,
    )


async def compare_all_sections(
    sections: list[IndexedChunk],
    bundles: dict[str, list[RetrievalHit]],
    *,
    contract_type: str | None = None,
    memory_context: str = "",
    settings: ReviewSettings | None = None,
    playbook_hints_by_document: dict[str, PlaybookHints] | None = None,
    categories_by_section: dict[str, list[str]] | None = None,
    related_by_section: dict | None = None,
    doc_catalog_categories: dict[str, list[str]] | None = None,
    retrieval_gate_applied_by_section: dict[str, bool] | None = None,
    coverage_gate_filtered_by_section: dict[str, bool] | None = None,
    allowed_document_ids: set[str] | None = None,
    extra_context_by_section: dict[str, str] | None = None,
    extra_user_context: str = "",
) -> tuple[list[SectionCompareItem], list[str], dict[str, int | float | str]]:
    cfg = settings or get_settings()
    hits_by_section = {s.section_id: bundles.get(s.section_id, []) for s in sections}
    titles_by_section = {s.section_id: (s.title or s.section_id) for s in sections}
    filtered_hits, hit_selection_stats = filter_hits_for_compare(
        hits_by_section,
        categories_by_section,
        section_titles_by_id=titles_by_section,
        settings=cfg,
        doc_catalog_categories=doc_catalog_categories,
        retrieval_gate_applied_by_section=retrieval_gate_applied_by_section,
        coverage_gate_filtered_by_section=coverage_gate_filtered_by_section,
        allowed_document_ids=allowed_document_ids,
    )

    selection_ipc: list[SectionCompareItem] = []
    compare_sections: list[IndexedChunk] = []
    for section in sections:
        sid = section.section_id
        raw = hits_by_section.get(sid) or []
        selected = filtered_hits.get(sid) or []
        if raw and not selected:
            selection_ipc.append(_selection_empty_ipc_item(section, len(raw)))
            continue
        if selected:
            compare_sections.append(section)
        elif extra_context_by_section and sid in extra_context_by_section:
            # MSO: obligation blocks present but section hits empty after filter —
            # still compare using obligation hit text in extra_context.
            compare_sections.append(section)

    quote_stats: dict[str, int] = {}
    max_tokens = effective_compare_max_tokens(cfg.section_compare_max_tokens, cfg)
    batches = split_batch_by_token_budget(
        compare_sections,
        batch_size=cfg.section_compare_batch_size,
        max_tokens=max_tokens,
        bundles=filtered_hits,
        settings=cfg,
        playbook_hints_by_document=playbook_hints_by_document,
        categories_by_section=categories_by_section,
        extra_context_by_section=extra_context_by_section,
    )
    split_stats = compare_batch_split_stats(
        len(compare_sections),
        batches,
        cfg.section_compare_batch_size,
    )
    est_max = max_batch_estimated_tokens(
        batches,
        filtered_hits,
        settings=cfg,
        playbook_hints_by_document=playbook_hints_by_document,
        categories_by_section=categories_by_section,
        extra_context_by_section=extra_context_by_section,
    )

    async def run_batch(batch: list[IndexedChunk]):
        batch_hits = {s.section_id: filtered_hits.get(s.section_id, []) for s in batch}
        batch_defer_stats: dict[str, int] = {}
        batch_extra = None
        if extra_context_by_section:
            batch_extra = {
                s.section_id: extra_context_by_section[s.section_id]
                for s in batch
                if s.section_id in extra_context_by_section
            }
        result = await compare_section_batch(
            batch,
            batch_hits,
            contract_type=contract_type,
            memory_context=memory_context,
            settings=cfg,
            playbook_hints_by_document=playbook_hints_by_document,
            quote_stats=quote_stats,
            related_by_section=related_by_section,
            categories_by_section=categories_by_section,
            extra_stats=batch_defer_stats,
            extra_context_by_section=batch_extra,
            extra_user_context=extra_user_context,
        )
        defer_stats_agg.update(batch_defer_stats)
        return result

    defer_stats_agg: dict[str, int] = {}
    inter_delay = max(0.0, float(cfg.section_compare_inter_batch_delay_seconds))
    if inter_delay > 0:
        results: list[Any] = []
        for index, batch in enumerate(batches):
            if index > 0:
                await asyncio.sleep(inter_delay)
            try:
                results.append(await run_batch(batch))
            except BaseException as exc:  # noqa: BLE001
                results.append(exc)
    else:
        results = await gather_limited(
            [run_batch(batch) for batch in batches],
            limit=cfg.section_compare_concurrency,
        )

    all_items: list[SectionCompareItem] = []
    all_warnings: list[str] = []
    failed_batches = 0
    transient_failures = 0
    for batch, result in zip(batches, results, strict=True):
        if isinstance(result, BaseException):
            failed_batches += 1
            logger.warning("compare batch failed: %s", result)
            batch_hits = {s.section_id: filtered_hits.get(s.section_id, []) for s in batch}
            failure_items = _failure_items(
                batch,
                reason=str(result),
                hits_by_section=batch_hits,
                transient_inconclusive=cfg.compare_failure_transient_inconclusive,
                obligation_section_cutover_mode=cfg.obligation_section_cutover_mode,
            )
            transient_failures += sum(
                1 for item in failure_items if item.status == ComplianceStatus.INCONCLUSIVE
            )
            all_items.extend(failure_items)
            continue
        items, warnings = result
        all_items.extend(items)
        all_warnings.extend(warnings)

    all_items = selection_ipc + all_items

    stats: dict[str, int | float | str] = {
        "llm_batches_actual": len(batches),
        "llm_batches_failed": failed_batches,
        "sections_truncated": len({w for w in all_warnings if "truncated" in w}),
        "compare_quote_anchored": quote_stats.get("compare_quote_anchored", 0),
        "compare_selection_empty_ipc_count": len(selection_ipc),
        "compare_hit_selection": hit_selection_stats,
        "compare_transient_failure_count": transient_failures,
        **split_stats,
        "compare_est_tokens_max_batch": est_max,
        "compare_token_pack_mode": cfg.compare_token_pack_mode,
        "compare_token_budget_mode": cfg.compare_token_budget_mode,
        **defer_stats_agg,
    }
    return all_items, all_warnings, stats
