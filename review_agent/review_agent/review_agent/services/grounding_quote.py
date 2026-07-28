"""Quote verification with optional LLM repair before MCP gate (P2-7)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from document_core.schemas.chunk import GetSectionRequest, GroundingCheckRequest
from document_core.schemas.compliance import ComplianceFinding, ComplianceStatus
from review_agent.clients.document_client import DocumentMCPClient
from review_agent.config import ReviewSettings
from review_agent.schemas.quote_repair import QuoteRepairResult
from review_agent.services.grounding_metrics import is_ipc_no_cite
from review_agent.services.quote_repair_llm import QuoteRepairJob, repair_quotes_batch
from review_agent.services.quote_validate import anchor_quote_in_haystack


def _grounded_in_requested_section(
    check: Any,
    section_id: str,
) -> bool:
    if not check.grounded:
        return False
    requested = (section_id or "").strip()
    if not requested:
        return True
    matched = (check.section_id or "").strip()
    if not matched:
        return True
    return matched == requested


async def _fetch_section_chunk(
    client: DocumentMCPClient,
    *,
    tenant_id: str,
    document_id: UUID,
    section_id: str,
) -> Any:
    if not section_id:
        return None
    return await client.get_section(
        GetSectionRequest(
            tenant_id=tenant_id,
            document_id=document_id,
            section_id=section_id,
        )
    )


async def _fetch_section_text(
    client: DocumentMCPClient,
    *,
    tenant_id: str,
    document_id: UUID,
    section_id: str,
) -> str:
    chunk = await _fetch_section_chunk(
        client,
        tenant_id=tenant_id,
        document_id=document_id,
        section_id=section_id,
    )
    if not chunk:
        return ""
    text = getattr(chunk, "text", None)
    if not isinstance(text, str):
        return ""
    return text.strip()


def _stamp_empty_section_meta(meta: dict[str, Any], *, missing: bool) -> None:
    meta["grounding_empty_section"] = True
    if missing:
        meta["grounding_section_missing"] = True
    else:
        meta["grounding_section_blank_text"] = True


async def _resolve_empty_section_text(
    client: DocumentMCPClient,
    *,
    tenant_id: str,
    document_id: UUID,
    section_id: str,
    quote: str,
    settings: ReviewSettings,
    section_cache: dict[tuple[str, str], list[Any]],
    meta: dict[str, Any],
    chunk_missing: bool,
    side: str = "policy",
) -> tuple[str, str, str | None]:
    """R10 Slice-2: store-local resolve when get_section is empty.

    Returns (section_id, source_text, resolved_section_id_or_none).
    """
    if not settings.grounding_section_resolve_ground_enabled:
        _stamp_empty_section_meta(meta, missing=chunk_missing)
        return section_id, "", None

    from review_agent.services.section_binding import (
        resolve_meta_from_result,
        resolve_section_from_store,
    )

    result = await resolve_section_from_store(
        client,
        tenant_id=tenant_id,
        document_id=document_id,
        section_id=section_id,
        quote=quote,
        cache=section_cache,
        min_quote_chars=settings.verdict_min_policy_quote_chars,
    )
    meta.update(resolve_meta_from_result(result, side=side))
    if result.ok and (result.text or "").strip() and result.reason != "exact":
        resolved = (result.section_id or "").strip()
        return resolved, result.text.strip(), resolved

    if result.ok and result.reason == "exact" and (result.text or "").strip():
        return section_id, result.text.strip(), None

    _stamp_empty_section_meta(meta, missing=chunk_missing)
    if result.reason == "ambiguous":
        meta["grounding_section_resolve_reason"] = "ambiguous"
    return section_id, "", None


_B3_MAX_ANCHOR_ATTEMPTS = 2
_B3_MAX_REPAIR_ATTEMPTS = 1


async def _anchor_and_recheck(
    *,
    quote: str,
    source_text: str,
    section_id: str,
    tenant_id: str,
    document_id: UUID,
    verify_fn: Any,
    meta: dict[str, Any],
) -> tuple[str, bool]:
    """One anchor attempt; MCP re-verify. No LLM. Returns (quote, ok).

    WAVE_5_B3: enforce ≤2 anchor attempts per side via meta ``b3_anchor_count``.
    """
    candidate = (quote or "").strip()
    if not candidate or not (source_text or "").strip():
        return candidate, False
    anchor_count = int(meta.get("b3_anchor_count") or 0)
    if anchor_count >= _B3_MAX_ANCHOR_ATTEMPTS:
        meta["b3_anchor_cap_hit"] = True
        return candidate, False
    meta["b3_anchor_count"] = anchor_count + 1

    anchored = anchor_quote_in_haystack(candidate, source_text)
    if not anchored:
        return candidate, False
    check = await verify_fn(
        GroundingCheckRequest(
            tenant_id=tenant_id,
            document_id=document_id,
            quote=anchored,
            section_id=section_id,
        )
    )
    if _grounded_in_requested_section(check, section_id):
        meta["grounding_anchor_used"] = True
        return anchored, True
    if check.grounded:
        meta["grounding_section_mismatch"] = True
        if check.section_id:
            meta["grounding_matched_section_id"] = check.section_id
    return candidate, False


async def verify_quote_with_repair(
    client: DocumentMCPClient,
    *,
    tenant_id: str,
    document_id: UUID,
    quote: str,
    section_id: str,
    settings: ReviewSettings,
    stats: dict[str, int],
    verify_fn: Any,
    skip_repair: bool = False,
    repaired_quote: str | None = None,
    section_cache: dict[tuple[str, str], list[Any]] | None = None,
    side: str = "policy",
) -> tuple[str, bool, dict[str, Any]]:
    """Verify quote via MCP; on failure optionally repair from section text and re-verify."""
    candidate = (repaired_quote or quote or "").strip()
    meta: dict[str, Any] = {}
    if not candidate:
        return "", True, meta

    check = await verify_fn(
        GroundingCheckRequest(
            tenant_id=tenant_id,
            document_id=document_id,
            quote=candidate,
            section_id=section_id,
        )
    )
    if _grounded_in_requested_section(check, section_id):
        if repaired_quote and repaired_quote != (quote or "").strip():
            meta["quote_repair_used"] = True
        return candidate, True, meta
    if check.grounded:
        meta["grounding_section_mismatch"] = True
        if check.section_id:
            meta["grounding_matched_section_id"] = check.section_id

    source_text = await _fetch_section_text(
        client,
        tenant_id=tenant_id,
        document_id=document_id,
        section_id=section_id,
    )
    working_section_id = (section_id or "").strip()
    cache = section_cache if section_cache is not None else {}
    if not source_text:
        chunk = await _fetch_section_chunk(
            client,
            tenant_id=tenant_id,
            document_id=document_id,
            section_id=working_section_id,
        )
        working_section_id, source_text, _resolved = await _resolve_empty_section_text(
            client,
            tenant_id=tenant_id,
            document_id=document_id,
            section_id=working_section_id,
            quote=candidate,
            settings=settings,
            section_cache=cache,
            meta=meta,
            chunk_missing=chunk is None,
            side=side,
        )
        if source_text and _resolved:
            recheck = await verify_fn(
                GroundingCheckRequest(
                    tenant_id=tenant_id,
                    document_id=document_id,
                    quote=candidate,
                    section_id=working_section_id,
                )
            )
            if _grounded_in_requested_section(recheck, working_section_id):
                return candidate, True, meta
    if source_text:
        anchored, anchored_ok = await _anchor_and_recheck(
            quote=candidate,
            source_text=source_text,
            section_id=working_section_id,
            tenant_id=tenant_id,
            document_id=document_id,
            verify_fn=verify_fn,
            meta=meta,
        )
        if anchored_ok:
            return anchored, True, meta
        candidate = anchored or candidate

    # B3c: after MCP fail, do not honor compare-validated skip_repair.
    if not settings.quote_repair_enabled:
        meta["b3_repair_skipped_reason"] = "repair_disabled"
        return candidate, False, meta
    if skip_repair:
        meta["b3_compare_validated_repair_unlocked"] = True

    if not source_text:
        if "grounding_empty_section" not in meta:
            meta["grounding_empty_section"] = True
        return candidate, False, meta

    repair_count = int(meta.get("b3_repair_count") or 0)
    if repair_count >= _B3_MAX_REPAIR_ATTEMPTS:
        meta["b3_repair_cap_hit"] = True
        return candidate, False, meta
    meta["b3_repair_count"] = repair_count + 1

    stats["quote_repair_attempts"] = stats.get("quote_repair_attempts", 0) + 1
    meta["grounding_repair_attempted"] = True
    from review_agent.services.quote_repair_llm import repair_quote_for_section

    repair = await repair_quote_for_section(
        source_text=source_text,
        candidate_quote=candidate,
        section_id=working_section_id,
        settings=settings,
    )
    repaired = (repair.repaired_quote or "").strip()
    if not repaired:
        return candidate, False, meta

    recheck = await verify_fn(
        GroundingCheckRequest(
            tenant_id=tenant_id,
            document_id=document_id,
            quote=repaired,
            section_id=working_section_id,
        )
    )
    if _grounded_in_requested_section(recheck, working_section_id):
        meta["quote_repair_used"] = True
        if repair.repair_notes:
            meta["quote_repair_notes"] = repair.repair_notes[:200]
        stats["quote_repair_success"] = stats.get("quote_repair_success", 0) + 1
        return repaired, True, meta

    if recheck.grounded:
        meta["grounding_section_mismatch"] = True
        if recheck.section_id:
            meta["grounding_matched_section_id"] = recheck.section_id

    # Anchor #2 (post-repair) — capped by b3_anchor_count inside helper.
    anchored, anchored_ok = await _anchor_and_recheck(
        quote=repaired,
        source_text=source_text,
        section_id=working_section_id,
        tenant_id=tenant_id,
        document_id=document_id,
        verify_fn=verify_fn,
        meta=meta,
    )
    if anchored_ok:
        meta["quote_repair_used"] = True
        if repair.repair_notes:
            meta["quote_repair_notes"] = repair.repair_notes[:200]
        stats["quote_repair_success"] = stats.get("quote_repair_success", 0) + 1
        return anchored, True, meta

    return candidate, False, meta


@dataclass
class _QuoteSideState:
    quote: str
    ok: bool = True
    meta: dict[str, Any] = field(default_factory=dict)
    repair_id: str | None = None
    repair_job: QuoteRepairJob | None = None
    resolved_section_id: str | None = None


@dataclass
class _FindingGroundState:
    finding: ComplianceFinding
    contract: _QuoteSideState | None = None
    policy: _QuoteSideState | None = None


async def _verify_side(
    client: DocumentMCPClient,
    *,
    tenant_id: str,
    document_id: UUID,
    quote: str,
    section_id: str,
    settings: ReviewSettings,
    verify_fn: Any,
    skip_repair: bool,
    defer_repair: bool,
    repair_id: str,
    section_cache: dict[tuple[str, str], list[Any]] | None = None,
    side: str = "policy",
) -> _QuoteSideState:
    candidate = (quote or "").strip()
    if not candidate:
        return _QuoteSideState(quote="", ok=True)

    working_section_id = (section_id or "").strip()
    resolved_section_id: str | None = None
    check = await verify_fn(
        GroundingCheckRequest(
            tenant_id=tenant_id,
            document_id=document_id,
            quote=candidate,
            section_id=working_section_id,
        )
    )
    if _grounded_in_requested_section(check, working_section_id):
        return _QuoteSideState(quote=candidate, ok=True)

    meta: dict[str, Any] = {}
    if check.grounded:
        meta["grounding_section_mismatch"] = True
        if check.section_id:
            meta["grounding_matched_section_id"] = check.section_id

    chunk = await _fetch_section_chunk(
        client,
        tenant_id=tenant_id,
        document_id=document_id,
        section_id=working_section_id,
    )
    chunk_missing = chunk is None
    source_text = ""
    if chunk is not None:
        raw = getattr(chunk, "text", None)
        if isinstance(raw, str):
            source_text = raw.strip()

    if not source_text:
        working_section_id, source_text, resolved_section_id = await _resolve_empty_section_text(
            client,
            tenant_id=tenant_id,
            document_id=document_id,
            section_id=working_section_id,
            quote=candidate,
            settings=settings,
            section_cache=section_cache if section_cache is not None else {},
            meta=meta,
            chunk_missing=chunk_missing,
            side=side,
        )
        if source_text and resolved_section_id:
            recheck = await verify_fn(
                GroundingCheckRequest(
                    tenant_id=tenant_id,
                    document_id=document_id,
                    quote=candidate,
                    section_id=working_section_id,
                )
            )
            if _grounded_in_requested_section(recheck, working_section_id):
                return _QuoteSideState(
                    quote=candidate,
                    ok=True,
                    meta=meta,
                    resolved_section_id=resolved_section_id,
                )
            if recheck.grounded:
                meta["grounding_section_mismatch"] = True
                if recheck.section_id:
                    meta["grounding_matched_section_id"] = recheck.section_id

    # Policy-only: after MCP fail, unique quote match in same doc (flag default OFF).
    if (
        side == "policy"
        and settings.grounding_policy_section_resolve_on_fail
        and candidate
    ):
        from document_core.services.quote_match import quote_matches
        from review_agent.services.section_binding import (
            resolve_meta_from_result,
            resolve_section_on_quote_fail,
        )

        current_ok = bool(source_text) and quote_matches(candidate, source_text)
        if not current_ok:
            fail_result = await resolve_section_on_quote_fail(
                client,
                tenant_id=tenant_id,
                document_id=document_id,
                section_id=working_section_id,
                quote=candidate,
                cache=section_cache if section_cache is not None else {},
                min_quote_chars=settings.verdict_min_policy_quote_chars,
            )
            meta.update(resolve_meta_from_result(fail_result, side="policy"))
            meta["policy_section_resolve_on_fail_attempted"] = True
            if fail_result.ok and fail_result.reason == "unique_quote_match":
                meta["policy_section_resolve_on_fail_used"] = True
                working_section_id = (fail_result.section_id or "").strip()
                source_text = (fail_result.text or "").strip()
                resolved_section_id = working_section_id
                recheck = await verify_fn(
                    GroundingCheckRequest(
                        tenant_id=tenant_id,
                        document_id=document_id,
                        quote=candidate,
                        section_id=working_section_id,
                    )
                )
                if _grounded_in_requested_section(recheck, working_section_id):
                    return _QuoteSideState(
                        quote=candidate,
                        ok=True,
                        meta=meta,
                        resolved_section_id=resolved_section_id,
                    )
            elif fail_result.reason == "ambiguous":
                meta["policy_section_resolve_on_fail_ambiguous"] = True

    if source_text:
        # Anchor #1 (pre-repair) — MCP re-verify required inside helper.
        anchored, anchored_ok = await _anchor_and_recheck(
            quote=candidate,
            source_text=source_text,
            section_id=working_section_id,
            tenant_id=tenant_id,
            document_id=document_id,
            verify_fn=verify_fn,
            meta=meta,
        )
        if anchored_ok:
            return _QuoteSideState(
                quote=anchored,
                ok=True,
                meta=meta,
                resolved_section_id=resolved_section_id,
            )
        candidate = anchored or candidate

    # B3c lock: after MCP fail, do not honor skip_repair from quote_validated_at_compare.
    if not settings.quote_repair_enabled:
        meta["b3_repair_skipped_reason"] = "repair_disabled"
        if not source_text and "grounding_empty_section" not in meta:
            _stamp_empty_section_meta(meta, missing=chunk_missing)
        return _QuoteSideState(
            quote=candidate,
            ok=False,
            meta=meta,
            resolved_section_id=resolved_section_id,
        )
    if skip_repair:
        meta["b3_compare_validated_repair_unlocked"] = True

    if not source_text:
        if "grounding_empty_section" not in meta:
            _stamp_empty_section_meta(meta, missing=chunk_missing)
        return _QuoteSideState(
            quote=candidate,
            ok=False,
            meta=meta,
            resolved_section_id=resolved_section_id,
        )

    repair_count = int(meta.get("b3_repair_count") or 0)
    if repair_count >= _B3_MAX_REPAIR_ATTEMPTS:
        meta["b3_repair_cap_hit"] = True
        return _QuoteSideState(
            quote=candidate,
            ok=False,
            meta=meta,
            resolved_section_id=resolved_section_id,
        )
    meta["b3_repair_count"] = repair_count + 1
    meta["grounding_repair_attempted"] = True

    if defer_repair:
        job = QuoteRepairJob(
            repair_id=repair_id,
            section_id=working_section_id,
            source_text=source_text,
            candidate_quote=candidate,
        )
        return _QuoteSideState(
            quote=candidate,
            ok=False,
            meta=meta,
            repair_id=repair_id,
            repair_job=job,
            resolved_section_id=resolved_section_id,
        )

    from review_agent.services.quote_repair_llm import repair_quote_for_section

    repair = await repair_quote_for_section(
        source_text=source_text,
        candidate_quote=candidate,
        section_id=working_section_id,
        settings=settings,
    )
    repaired = (repair.repaired_quote or "").strip()
    if not repaired:
        return _QuoteSideState(
            quote=candidate,
            ok=False,
            meta=meta,
            resolved_section_id=resolved_section_id,
        )

    recheck = await verify_fn(
        GroundingCheckRequest(
            tenant_id=tenant_id,
            document_id=document_id,
            quote=repaired,
            section_id=working_section_id,
        )
    )
    if _grounded_in_requested_section(recheck, working_section_id):
        meta["quote_repair_used"] = True
        if repair.repair_notes:
            meta["quote_repair_notes"] = repair.repair_notes[:200]
        return _QuoteSideState(
            quote=repaired,
            ok=True,
            meta=meta,
            resolved_section_id=resolved_section_id,
        )

    if recheck.grounded:
        meta["grounding_section_mismatch"] = True
        if recheck.section_id:
            meta["grounding_matched_section_id"] = recheck.section_id

    # Anchor #2 (post-repair) — capped by b3_anchor_count.
    anchored, anchored_ok = await _anchor_and_recheck(
        quote=repaired,
        source_text=source_text,
        section_id=working_section_id,
        tenant_id=tenant_id,
        document_id=document_id,
        verify_fn=verify_fn,
        meta=meta,
    )
    if anchored_ok:
        meta["quote_repair_used"] = True
        if repair.repair_notes:
            meta["quote_repair_notes"] = repair.repair_notes[:200]
        return _QuoteSideState(
            quote=anchored,
            ok=True,
            meta=meta,
            resolved_section_id=resolved_section_id,
        )
    return _QuoteSideState(
        quote=candidate,
        ok=False,
        meta=meta,
        resolved_section_id=resolved_section_id,
    )


async def _apply_repair_to_side(
    client: DocumentMCPClient,
    *,
    tenant_id: str,
    document_id: UUID,
    section_id: str,
    side: _QuoteSideState,
    repaired_map: dict[str, Any],
    stats: dict[str, int],
    verify_fn: Any,
) -> _QuoteSideState:
    if side.ok or side.repair_id is None:
        return side
    repair = repaired_map.get(side.repair_id)
    if repair is None:
        stats["quote_repair_attempts"] = stats.get("quote_repair_attempts", 0) + 1
        return side

    stats["quote_repair_attempts"] = stats.get("quote_repair_attempts", 0) + 1
    repaired = (repair.repaired_quote or "").strip()
    meta = dict(side.meta)
    resolved = side.resolved_section_id
    if not repaired:
        return _QuoteSideState(
            quote=side.quote, ok=False, meta=meta, resolved_section_id=resolved
        )

    recheck = await verify_fn(
        GroundingCheckRequest(
            tenant_id=tenant_id,
            document_id=document_id,
            quote=repaired,
            section_id=section_id,
        )
    )
    if _grounded_in_requested_section(recheck, section_id):
        meta["quote_repair_used"] = True
        if repair.repair_notes:
            meta["quote_repair_notes"] = repair.repair_notes[:200]
        stats["quote_repair_success"] = stats.get("quote_repair_success", 0) + 1
        return _QuoteSideState(
            quote=repaired, ok=True, meta=meta, resolved_section_id=resolved
        )

    if recheck.grounded:
        meta["grounding_section_mismatch"] = True
        if recheck.section_id:
            meta["grounding_matched_section_id"] = recheck.section_id

    source_text = ""
    if side.repair_job is not None:
        source_text = side.repair_job.source_text or ""
    if not source_text:
        source_text = await _fetch_section_text(
            client,
            tenant_id=tenant_id,
            document_id=document_id,
            section_id=section_id,
        )
    if source_text:
        anchored, anchored_ok = await _anchor_and_recheck(
            quote=repaired,
            source_text=source_text,
            section_id=section_id,
            tenant_id=tenant_id,
            document_id=document_id,
            verify_fn=verify_fn,
            meta=meta,
        )
        if anchored_ok:
            meta["quote_repair_used"] = True
            if repair.repair_notes:
                meta["quote_repair_notes"] = repair.repair_notes[:200]
            stats["quote_repair_success"] = stats.get("quote_repair_success", 0) + 1
            return _QuoteSideState(
                quote=anchored, ok=True, meta=meta, resolved_section_id=resolved
            )

    return _QuoteSideState(
        quote=side.quote, ok=False, meta=meta, resolved_section_id=resolved
    )


async def ground_findings_quotes(
    client: DocumentMCPClient,
    *,
    tenant_id: str,
    contract_document_id: UUID,
    findings: list[ComplianceFinding],
    settings: ReviewSettings,
) -> tuple[list[ComplianceFinding], dict[str, int]]:
    """Verify and optionally batch-repair quotes for all findings."""
    stats: dict[str, int] = {
        "quote_repair_attempts": 0,
        "quote_repair_success": 0,
        "quote_repair_batch_calls": 0,
    }
    use_batch_repair = settings.quote_repair_enabled and settings.quote_repair_batch_enabled
    states: list[_FindingGroundState] = []
    repair_jobs: list[QuoteRepairJob] = []
    section_cache: dict[tuple[str, str], list[Any]] = {}

    for finding in findings:
        # R6: skip MCP only for IPC with no cite claim. IPC that already has
        # quotes falls through to the verify path (no True coerce).
        if is_ipc_no_cite(finding):
            states.append(_FindingGroundState(finding=finding))
            continue
        if not finding.contract_quote and not finding.policy_quote:
            states.append(_FindingGroundState(finding=finding))
            continue

        compare_validated = bool((finding.metadata or {}).get("quote_validated_at_compare"))
        populated_policy = bool((finding.metadata or {}).get("policy_quote_populated"))
        compare_skip = (
            compare_validated and settings.grounding_skip_compare_validated_quotes
        )
        if (
            settings.grounding_quote_repair_before_keep_flag
            and settings.grounding_downgrade_mode == "keep_status_flag"
        ):
            compare_skip = False
        # B3c lock: contract side never skips repair solely due to compare-validated.
        # _verify_side also unlocks after MCP fail (defense in depth).
        contract_skip_repair = False
        contract_defer_repair = use_batch_repair
        # G2c lock: populated policy quotes must MCP-verify; allow repair if verify fails.
        # Non-populated policy keeps compare-skip optimization; B3c unlock still applies
        # inside _verify_side after MCP fail.
        policy_skip_repair = False if populated_policy else compare_skip
        policy_defer_repair = use_batch_repair and not policy_skip_repair

        gs = _FindingGroundState(finding=finding)
        if finding.contract_quote:
            gs.contract = await _verify_side(
                client,
                tenant_id=tenant_id,
                document_id=contract_document_id,
                quote=finding.contract_quote,
                section_id=finding.contract_section_id or "",
                settings=settings,
                verify_fn=client.verify_quote,
                skip_repair=contract_skip_repair,
                defer_repair=contract_defer_repair,
                repair_id=f"{finding.finding_id}:contract",
                section_cache=section_cache,
                side="contract",
            )
            if gs.contract.repair_job is not None:
                repair_jobs.append(gs.contract.repair_job)

        if finding.policy_quote and finding.policy_document_id:
            gs.policy = await _verify_side(
                client,
                tenant_id=tenant_id,
                document_id=finding.policy_document_id,
                quote=finding.policy_quote,
                section_id=finding.policy_section_id or "",
                settings=settings,
                verify_fn=client.verify_policy_quote,
                skip_repair=policy_skip_repair,
                defer_repair=policy_defer_repair,
                repair_id=f"{finding.finding_id}:policy",
                section_cache=section_cache,
                side="policy",
            )
            if gs.policy.repair_job is not None:
                repair_jobs.append(gs.policy.repair_job)
            if populated_policy and gs.policy is not None and not gs.policy.ok:
                gs.policy.meta["policy_populate_mcp_fail"] = True
        elif (finding.policy_quote or "").strip() and not finding.policy_document_id:
            gs.policy = _QuoteSideState(
                quote=(finding.policy_quote or "").strip(),
                ok=False,
                meta={"grounding_orphan_policy_quote": True},
            )

        states.append(gs)

    repaired_map: dict[str, QuoteRepairResult] = {}
    if repair_jobs:
        repaired_map = await repair_quotes_batch(repair_jobs, settings=settings, stats=stats)

    for gs in states:
        if gs.contract and gs.contract.repair_job is not None:
            gs.contract = await _apply_repair_to_side(
                client,
                tenant_id=tenant_id,
                document_id=contract_document_id,
                section_id=(
                    gs.contract.resolved_section_id
                    or gs.finding.contract_section_id
                    or ""
                ),
                side=gs.contract,
                repaired_map=repaired_map,
                stats=stats,
                verify_fn=client.verify_quote,
            )
        if gs.policy and gs.policy.repair_job is not None:
            gs.policy = await _apply_repair_to_side(
                client,
                tenant_id=tenant_id,
                document_id=gs.finding.policy_document_id,
                section_id=(
                    gs.policy.resolved_section_id
                    or gs.finding.policy_section_id
                    or ""
                ),
                side=gs.policy,
                repaired_map=repaired_map,
                stats=stats,
                verify_fn=client.verify_policy_quote,
            )

    return states, stats


def _side_grounding_meta_key(side: str, key: str) -> str:
    """B3-R7 prefixed key: contract_grounding_* / policy_grounding_*."""
    if key.startswith("grounding_"):
        return f"{side}_{key}"
    return f"{side}_grounding_{key}"


def _merge_side_grounding_meta(
    quote_meta: dict[str, Any],
    side_meta: dict[str, Any],
    *,
    side: str,
) -> None:
    """Dual-write prefixed side keys + legacy unprefixed (last writer still wins)."""
    for key, value in side_meta.items():
        quote_meta[_side_grounding_meta_key(side, key)] = value
        quote_meta[key] = value


def _failed_side_quotes(
    *,
    contract_quote: str,
    policy_quote: str,
    contract_ok: bool,
    policy_ok: bool,
    meta: dict[str, Any],
) -> tuple[str, str]:
    """G2a-R2: never blank failed quotes; stash prior_* copies for dump honesty."""
    kept_contract = contract_quote or ""
    kept_policy = policy_quote or ""
    if not contract_ok and kept_contract:
        meta["prior_contract_quote"] = kept_contract
    if not policy_ok and kept_policy:
        meta["prior_policy_quote"] = kept_policy
    if not contract_ok and not policy_ok:
        meta["grounding_failed_side"] = "both"
    elif not contract_ok:
        meta["grounding_failed_side"] = "contract"
    elif not policy_ok:
        meta["grounding_failed_side"] = "policy"
    return kept_contract, kept_policy


def finalize_grounded_finding(
    gs: _FindingGroundState,
    *,
    settings: ReviewSettings,
    warnings: list[str],
) -> ComplianceFinding | None:
    """Apply grounding outcomes and downgrade rules for one finding."""
    finding = gs.finding
    if is_ipc_no_cite(finding):
        # R6 F3: honest meta always; grounded False only when setting enabled.
        # Never set grounding_failed on IPC-no-cite.
        meta = dict(finding.metadata or {})
        meta["grounding_skip_reason"] = "ipc_no_quote_claim"
        meta["cite_claim"] = False
        grounded = False if settings.grounding_ipc_mark_ungrounded else True
        return finding.model_copy(update={"grounded": grounded, "metadata": meta})

    if gs.contract is None and gs.policy is None:
        return None

    contract_quote = gs.contract.quote if gs.contract else finding.contract_quote
    policy_quote = gs.policy.quote if gs.policy else finding.policy_quote
    contract_ok = gs.contract.ok if gs.contract else True
    policy_ok = gs.policy.ok if gs.policy else True
    # B3-R7: dual-write contract_grounding_* / policy_grounding_* + legacy unprefixed.
    quote_meta: dict[str, Any] = {}
    if gs.contract:
        _merge_side_grounding_meta(quote_meta, gs.contract.meta, side="contract")
    if gs.policy:
        _merge_side_grounding_meta(quote_meta, gs.policy.meta, side="policy")

    id_updates: dict[str, Any] = {}
    if gs.contract and gs.contract.resolved_section_id:
        id_updates["contract_section_id"] = gs.contract.resolved_section_id
    if gs.policy and gs.policy.resolved_section_id:
        id_updates["policy_section_id"] = gs.policy.resolved_section_id

    ok = contract_ok and policy_ok
    if (
        not ok
        and settings.grounding_relax_compliant_empty_policy
        and finding.status == ComplianceStatus.COMPLIANT
        and contract_ok
        and not (finding.policy_quote or "").strip()
    ):
        from review_agent.services.quote_validate import allows_compliant_without_policy_quote

        if allows_compliant_without_policy_quote(
            finding.status,
            finding.rationale,
            contract_ok=contract_ok,
        ):
            ok = True
            policy_ok = True

    if ok:
        meta = dict(finding.metadata or {})
        meta.update(quote_meta)
        return finding.model_copy(
            update={
                "grounded": True,
                "contract_quote": contract_quote,
                "policy_quote": policy_quote,
                "metadata": meta,
                **id_updates,
            }
        )

    if settings.grounding_downgrade_mode == "keep_status_flag":
        meta = dict(finding.metadata or {})
        meta.update(quote_meta)
        meta["grounding_failed"] = True
        kept_c, kept_p = _failed_side_quotes(
            contract_quote=contract_quote or "",
            policy_quote=policy_quote or "",
            contract_ok=contract_ok,
            policy_ok=policy_ok,
            meta=meta,
        )
        warnings.append(f"finding ungrounded (status kept): {finding.dimension_label}")
        return finding.model_copy(
            update={
                "grounded": False,
                "contract_quote": kept_c,
                "policy_quote": kept_p,
                "metadata": meta,
                **id_updates,
            }
        )

    if settings.grounding_downgrade_not_drop:
        meta = dict(finding.metadata or {})
        meta.update(quote_meta)
        meta["grounding_failed"] = True
        meta["prior_status"] = finding.status.value
        kept_c, kept_p = _failed_side_quotes(
            contract_quote=contract_quote or "",
            policy_quote=policy_quote or "",
            contract_ok=contract_ok,
            policy_ok=policy_ok,
            meta=meta,
        )
        warnings.append(
            f"finding downgraded to INCONCLUSIVE (grounding failed): {finding.dimension_label}"
        )
        return finding.model_copy(
            update={
                "status": ComplianceStatus.INCONCLUSIVE,
                "grounded": False,
                "metadata": meta,
                "contract_quote": kept_c,
                "policy_quote": kept_p,
                **id_updates,
            }
        )

    warnings.append(f"finding dropped (grounding failed): {finding.dimension_label}")
    return None
