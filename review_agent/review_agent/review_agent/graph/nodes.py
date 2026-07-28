"""LangGraph nodes for section-first contract compliance review."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from document_core.schemas.chunk import (
    DocumentKind,
    IndexedChunk,
    IngestRequest,
    IngestResult,
    ListSectionsRequest,
    StructureConfidence,
)
from document_core.schemas.registry import RegisterContractRequest
from document_core.services.registry import stable_contract_document_id
from document_core.schemas.compliance import ComplianceStatus, ReviewReport
from review_agent.clients.document_client import DocumentMCPClient
from review_agent.config import get_settings
from review_agent.errors import FatalPipelineError
from review_agent.models.llm_gateway import get_llm_limiter_stats
from review_agent.reports.generator import render_markdown_report
from review_agent.reports.summary_llm import maybe_llm_summary_paragraph
from review_agent.services.finding_enrich import (
    build_policy_title_map,
    enrich_findings_policy_titles,
)
from review_agent.services.guard_pass import run_guard_pass
from review_agent.services.grounding_quote import finalize_grounded_finding, ground_findings_quotes
from review_agent.services.review_artifact import build_review_artifact
from review_agent.services.review_coverage_summary import apply_authoritative_compare_coverage
from review_agent.services.review_trust import derive_review_trust_fields
from review_agent.services.routing_tenant import obligation_routing_active
from review_agent.services.section_coverage import ensure_section_coverage, reviewable_sections
from review_agent.services.section_gap_status import gap_status_summary
from review_agent.state.review_state import ReviewState


async def _ingest_contract_from_text(
    state: ReviewState,
    client: DocumentMCPClient,
    contract_text: str,
) -> UUID:
    tenant_id = state["tenant_id"]
    thread_id = str(state.get("thread_id") or "inline")
    contract_ref = f"query-review-{thread_id}"
    document_id = stable_contract_document_id(tenant_id, contract_ref)
    title = str(state.get("contract_title") or "Contract").strip() or "Contract"
    contract_type = state.get("contract_type")

    await client.register_contract(
        RegisterContractRequest(
            tenant_id=tenant_id,
            contract_ref=contract_ref,
            title=title,
            document_id=document_id,
            contract_type=contract_type,
        )
    )
    await client.ingest_document(
        IngestRequest(
            tenant_id=tenant_id,
            document_id=document_id,
            title=title,
            kind=DocumentKind.CONTRACT,
            text=contract_text,
            metadata={
                "contract_ref": contract_ref,
                "contract_type": contract_type,
                "source": "inline_contract_text",
            },
        )
    )
    return document_id


async def contract_parser_node(state: ReviewState, client: DocumentMCPClient) -> dict[str, Any]:
    doc_id_raw = state.get("contract_document_id")
    contract_text = str(state.get("contract_text") or "").strip()
    load_warnings: list[str] = []

    if not doc_id_raw and contract_text:
        document_id = await _ingest_contract_from_text(state, client, contract_text)
        doc_id_raw = str(document_id)
        load_warnings.append("ingested contract from contract_text before review")

    if not doc_id_raw:
        raise ValueError("contract_document_id or contract_text is required")

    document_id = UUID(str(doc_id_raw))
    sections = await client.list_sections(
        ListSectionsRequest(
            tenant_id=state["tenant_id"],
            document_id=document_id,
            kind=DocumentKind.CONTRACT,
        )
    )
    if not sections:
        raise ValueError(f"contract document not indexed: {document_id}")

    title = (
        state.get("contract_title")
        or str(sections[0].metadata.get("document_title") or "").strip()
        or "Contract"
    )
    ingest_result = IngestResult(
        document_id=document_id,
        tenant_id=state["tenant_id"],
        kind=DocumentKind.CONTRACT,
        title=title,
        parent_count=len(sections),
        child_count=0,
        structure_confidence=_infer_structure_confidence(sections),
        warnings=(
            ["loaded existing contract by document_id"]
            if not load_warnings
            else load_warnings
        ),
    )
    parser_warnings = list(ingest_result.warnings)
    if ingest_result.structure_confidence == StructureConfidence.LOW:
        parser_warnings.append(
            "contract structure_confidence=low: section split may be incomplete — review coverage limited"
        )
    return {
        "contract_document_id": str(document_id),
        "ingest_result": ingest_result,
        "contract_sections": sections,
        "warnings": parser_warnings,
    }


def _infer_structure_confidence(sections: list) -> StructureConfidence:
    count = len(sections)
    total_chars = sum(len(getattr(section, "text", "") or "") for section in sections)
    if count == 1 and total_chars > 3000:
        return StructureConfidence.LOW
    if count < 3 and total_chars > 5000:
        return StructureConfidence.LOW
    if count >= 5:
        return StructureConfidence.HIGH
    if count >= 2:
        return StructureConfidence.MEDIUM
    return StructureConfidence.LOW


async def _index_one_policy_doc(
    *,
    tenant_id: str,
    doc_id: str,
    client: DocumentMCPClient,
    indexed_ids: set[str],
    title: str | None = None,
    policy_type: str | None = None,
) -> tuple[dict[str, Any] | None, str | None]:
    if not doc_id or doc_id in indexed_ids:
        return None, None
    try:
        sections = await client.list_sections(
            ListSectionsRequest(
                tenant_id=tenant_id,
                document_id=UUID(doc_id),
                kind=DocumentKind.POLICY,
            )
        )
    except (ValueError, TypeError):
        return None, f"scoped policy {doc_id!r} has invalid document_id"
    if not sections:
        return None, f"scoped policy {doc_id!r} not found in document store"
    return (
        {
            "document_id": doc_id,
            "title": title
            or sections[0].metadata.get("document_title")
            or sections[0].title
            or "Policy",
            "policy_type": policy_type,
        },
        None,
    )


async def index_policies_node(state: ReviewState, client: DocumentMCPClient) -> dict[str, Any]:
    settings = get_settings()
    warnings: list[str] = []
    indexed_policies: list[dict[str, Any]] = list(state.get("indexed_policies") or [])
    indexed_ids = {str(entry.get("document_id")) for entry in indexed_policies if entry.get("document_id")}
    tenant_id = state["tenant_id"]

    for entry in state.get("discovered_policies") or []:
        doc_id = str(entry.get("document_id") or "")
        policy_entry, warn = await _index_one_policy_doc(
            tenant_id=tenant_id,
            doc_id=doc_id,
            client=client,
            indexed_ids=indexed_ids,
            title=entry.get("title"),
            policy_type=entry.get("policy_type"),
        )
        if warn:
            warnings.append(warn)
        if policy_entry:
            indexed_policies.append(policy_entry)
            indexed_ids.add(doc_id)

    newly_indexed: list[str] = []
    if obligation_routing_active(tenant_id, settings):
        candidates = [
            str(doc_id).strip()
            for doc_id in (state.get("obligation_routing_candidate_doc_ids") or [])
            if str(doc_id).strip()
        ]
        if settings.review_policy_scope == "request":
            scope_ids = state.get("policy_document_ids")
            if scope_ids:
                scope_set = {str(doc_id).strip() for doc_id in scope_ids}
                candidates = [doc_id for doc_id in candidates if doc_id in scope_set]
        for doc_id in candidates:
            policy_entry, warn = await _index_one_policy_doc(
                tenant_id=tenant_id,
                doc_id=doc_id,
                client=client,
                indexed_ids=indexed_ids,
            )
            if warn:
                warnings.append(warn)
            if policy_entry:
                indexed_policies.append(policy_entry)
                indexed_ids.add(doc_id)
                newly_indexed.append(doc_id)

    result: dict[str, Any] = {
        "warnings": warnings,
        "indexed_policies": indexed_policies,
    }
    if obligation_routing_active(tenant_id, settings):
        merged_ids = list(
            dict.fromkeys(list(state.get("discovered_policy_document_ids") or []) + newly_indexed)
        )
        result["discovered_policy_document_ids"] = merged_ids
        result["policy_document_ids"] = merged_ids
        result["compliance_stats"] = {
            **dict(state.get("compliance_stats") or {}),
            "routing_candidates_merged_at_index": len(newly_indexed),
        }
    return result


async def clause_detection_node(state: ReviewState, client: DocumentMCPClient) -> dict[str, Any]:
    existing = state.get("contract_sections")
    if existing:
        return {"contract_sections": existing}

    ingest = state["ingest_result"]
    sections = await client.list_sections(
        ListSectionsRequest(
            tenant_id=state["tenant_id"],
            document_id=ingest.document_id,
            kind=DocumentKind.CONTRACT,
        )
    )
    return {"contract_sections": sections}


async def grounding_node(state: ReviewState, client: DocumentMCPClient) -> dict[str, Any]:
    settings = get_settings()
    try:
        return await _grounding_node_impl(state, client, settings)
    except FatalPipelineError:
        raise
    except Exception as exc:  # noqa: BLE001
        if not settings.grounding_branch_fail_open:
            raise
        prior = dict(state.get("compliance_stats") or {})
        findings = list(state.get("findings") or [])
        return {
            "grounded_findings": findings,
            "warnings": [f"grounding branch failed (fail-open): {exc}"],
            "section_coverage": dict(state.get("section_coverage") or {}),
            "compliance_stats": {
                **prior,
                "grounding_fail_open": True,
                "grounding_fail_reason": str(exc)[:500],
            },
        }


async def _grounding_node_impl(
    state: ReviewState,
    client: DocumentMCPClient,
    settings,
) -> dict[str, Any]:
    ingest = state["ingest_result"]
    grounded: list = []
    warnings: list[str] = []
    title_map = build_policy_title_map(
        state.get("indexed_policies") or [],
        state.get("discovered_policies"),
    )
    findings = enrich_findings_policy_titles(state.get("findings") or [], title_map)

    ql_findings_stats: dict[str, int] = {
        "quote_label_topic_mismatch_findings_detected": 0,
        "quote_label_topic_mismatch_findings_downgraded": 0,
    }
    if (
        settings.compare_quote_label_topic_guard_enabled
        and settings.compare_quote_label_topic_guard_on_findings
    ):
        from review_agent.services.quote_label_topic_guard import (
            apply_quote_label_topic_guard_to_findings_stats,
        )

        findings, ql_findings_stats = apply_quote_label_topic_guard_to_findings_stats(
            list(findings),
            enabled=True,
            counter_only=settings.compare_quote_label_topic_counter_only,
        )
        fd = int(ql_findings_stats.get("quote_label_topic_mismatch_findings_downgraded") or 0)
        det = int(ql_findings_stats.get("quote_label_topic_mismatch_findings_detected") or 0)
        if fd:
            warnings.append(
                f"quote-label topic guard (findings) downgraded {fd} finding(s)"
            )
        elif det and settings.compare_quote_label_topic_counter_only:
            warnings.append(
                f"quote-label topic guard (findings) detected {det} finding(s) (counter-only)"
            )

    ground_states, grounding_stats = await ground_findings_quotes(
        client,
        tenant_id=state["tenant_id"],
        contract_document_id=ingest.document_id,
        findings=findings,
        settings=settings,
    )
    for gs in ground_states:
        finalized = finalize_grounded_finding(
            gs,
            settings=settings,
            warnings=warnings,
        )
        if finalized is not None:
            grounded.append(finalized)

    guard_stats: dict[str, int] = {}
    if settings.guard_pass_enabled:
        grounded, guard_warnings, guard_stats = await run_guard_pass(
            grounded,
            settings=settings,
        )
        warnings.extend(guard_warnings)

    section_coverage_meta = dict(state.get("section_coverage") or {})
    if settings.grounding_rerun_coverage and settings.enforce_section_coverage:
        raw_sections = state.get("section_review_sections") or state.get("contract_sections") or []
        reviewable = reviewable_sections(
            [IndexedChunk.model_validate(s) for s in raw_sections],
            min_chars=settings.review_min_section_chars,
        )
        coverage = ensure_section_coverage(
            reviewable,
            grounded,
            min_chars=settings.review_min_section_chars,
        )
        grounded = coverage.findings
        section_coverage_meta = {
            **section_coverage_meta,
            "post_grounding_reviewable_count": coverage.reviewable_count,
            "post_grounding_uncovered_before": coverage.uncovered_before,
            "post_grounding_backfill_count": coverage.backfill_count,
        }
        warnings.extend(coverage.warnings)

    from review_agent.services.finding_dedupe import arbitrate_findings

    grounded, grounding_arbitration_removed = arbitrate_findings(grounded)
    compliance_stats = {
        **dict(state.get("compliance_stats") or {}),
        **grounding_stats,
        **guard_stats,
        "quote_label_topic_mismatch_findings_detected": int(
            ql_findings_stats.get("quote_label_topic_mismatch_findings_detected") or 0
        ),
        "quote_label_topic_mismatch_findings_downgraded": int(
            ql_findings_stats.get("quote_label_topic_mismatch_findings_downgraded") or 0
        ),
    }
    if grounding_arbitration_removed:
        prior = int(compliance_stats.get("finding_arbitration_removed") or 0)
        compliance_stats["finding_arbitration_removed"] = prior + grounding_arbitration_removed
        warnings.append(
            f"post-grounding arbitrate removed {grounding_arbitration_removed} duplicate/contradictory finding(s)"
        )

    from review_agent.services.verdict_trust import apply_verdict_trust_gates

    grounded, vt_warnings, vt_stats = apply_verdict_trust_gates(grounded, settings=settings)
    warnings.extend(vt_warnings)
    compliance_stats.update(vt_stats)

    return {
        "grounded_findings": grounded,
        "warnings": warnings,
        "section_coverage": section_coverage_meta,
        "compliance_stats": compliance_stats,
    }


async def report_node(state: ReviewState, client: DocumentMCPClient) -> dict[str, Any]:
    _ = client
    settings = get_settings()
    ingest = state["ingest_result"]
    findings = state.get("grounded_findings") or []
    stats = dict(state.get("compliance_stats") or {})
    limiter_stats = get_llm_limiter_stats()
    stats["llm_rate_limit_events"] = limiter_stats.get("rate_limit_events", 0)
    stats["llm_rate_limit_retry_attempts"] = limiter_stats.get("rate_limit_retry_attempts", 0)
    for key, value in limiter_stats.items():
        if key.startswith("mistral_rate_limit_"):
            stats[key] = value
    from review_agent.services.mcp_search_cache import cache_stats

    stats.update(cache_stats())
    from review_agent.resilience.circuit_breaker import (
        breaker_open_events,
        breaker_open_events_llm,
        breaker_open_events_mcp,
    )

    stats["breaker_open_events"] = breaker_open_events()
    stats["breaker_open_events_llm"] = breaker_open_events_llm()
    stats["breaker_open_events_mcp"] = breaker_open_events_mcp()
    from review_agent.resilience.mcp_limiter import get_mcp_limiter_stats

    stats.update(get_mcp_limiter_stats())
    stats["policy_conflict_count"] = sum(
        1 for f in findings if f.status == ComplianceStatus.POLICY_CONFLICT
    )
    coverage_meta = dict(state.get("section_coverage") or {})
    finding_section_ids = sorted(
        {f.contract_section_id for f in findings if f.contract_section_id}
    )
    gap_summary = gap_status_summary(findings)
    gap_summary["compare_omitted_recovered"] = int(
        (state.get("final_verify_stats") or {}).get("compare_omitted_recovered") or 0
    )
    from review_agent.services.review_confidence import compute_review_confidence_metrics

    reviewable_count = int(coverage_meta.get("reviewable_count") or 0)
    review_confidence = compute_review_confidence_metrics(
        findings,
        sections_total=reviewable_count or None,
    )
    stats["review_confidence"] = review_confidence

    engine_diagnosis: dict[str, Any] = {}
    if settings.engine_diagnosis_enabled:
        from review_agent.services.engine_diagnosis import build_engine_diagnosis

        engine_diagnosis = build_engine_diagnosis(
            state=state,
            findings=findings,
            compliance_stats=stats,
            final_verify_stats=dict(state.get("final_verify_stats") or {}),
            gap_status_summary=gap_summary,
            review_confidence=review_confidence,
        )
        stats["engine_diagnosis"] = engine_diagnosis

    artifact = build_review_artifact(
        state,
        findings=findings,
        settings=settings,
        engine_diagnosis=engine_diagnosis,
        compliance_stats=stats,
    )
    # Phase D — authoritative X/Y after final findings (overwrites L423/L584 unique).
    artifact, coverage_meta, stats = apply_authoritative_compare_coverage(
        artifact=artifact,
        findings=findings,
        coverage_meta=coverage_meta,
        compliance_stats=stats,
    )
    _trust_field_names = {
        "incomplete",
        "incomplete_reasons",
        "degraded",
        "degraded_reasons",
        "response_usable",
    }
    report = ReviewReport(
        tenant_id=state["tenant_id"],
        contract_document_id=ingest.document_id,
        contract_title=state.get("contract_title") or ingest.title,
        findings=findings,
        warnings=list(state.get("warnings") or []),
        structure_confidence=ingest.structure_confidence.value,
        metadata={
            "thread_id": state.get("thread_id"),
            "memory_hits": len(state.get("memory_hits") or []),
            "review_policy_source": settings.review_policy_scope,
            "contract_document_id": str(ingest.document_id),
            "compliance_stats": stats,
            "section_retrieval_count": len(state.get("section_retrieval_by_id") or {}),
            "section_compare_count": len(state.get("section_compare_items") or []),
            "gap_section_count": len(state.get("gap_section_ids") or []),
            "unclear_finding_count": len(state.get("unclear_finding_ids") or []),
            "conflict_pair_count": len(state.get("conflict_pairs") or []),
            "final_verify_stats": dict(state.get("final_verify_stats") or {}),
            "section_coverage": coverage_meta,
            "reviewable_section_count": coverage_meta.get("reviewable_count", 0),
            "finding_section_ids": finding_section_ids,
            "discovered_policy_document_ids": list(
                state.get("discovered_policy_document_ids") or []
            ),
            "routing_topics": list((state.get("contract_routing") or {}).get("topics") or []),
            "discovery_warnings": list(state.get("discovery_warnings") or []),
            "pipeline": "section_first",
            "gap_status_summary": gap_summary,
            "engine_diagnosis": engine_diagnosis,
            "artifact": artifact.model_dump(mode="json"),
        },
    )
    if settings.review_emit_trust_flags:
        trust = derive_review_trust_fields(report=report, artifact=artifact)
        artifact = artifact.model_copy(update=trust)
        report.metadata["artifact"] = artifact.model_dump(mode="json")
    else:
        report.metadata["artifact"] = artifact.model_dump(
            mode="json",
            exclude=_trust_field_names,
        )
    llm_paragraph, llm_warning = await maybe_llm_summary_paragraph(
        report,
        artifact=artifact,
        settings=settings,
    )
    if llm_warning:
        report.warnings.append(llm_warning)
    backfill_count = int(coverage_meta.get("backfill_count") or 0)
    if backfill_count > 0:
        report.warnings.append(f"{backfill_count} section(s) required coverage backfill")
    if state.get("memory_context"):
        report.metadata["memory_context_preview"] = state["memory_context"][:500]
    report.summary_markdown = render_markdown_report(
        report,
        artifact=artifact,
        llm_summary_paragraph=llm_paragraph,
    )
    return {"report": report}
