"""Case 3 — ScopedReviewAgent: one clause vs policy (locate → search → compare)."""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from document_core.schemas.chunk import SearchRequest
from legal_ai_platform.agents.base.base_agent import BaseAgent
from legal_ai_platform.agents.contracts.quote_check import (
    NO_CONTRACT_ID_ONLY_SUMMARY,
    NO_CONTRACT_SUMMARY,
    quote_ok,
)
from legal_ai_platform.agents.review.scoped_compare_llm import (
    HttpScopedCompareLLM,
    ScopedCompareLLM,
    ScopedCompareResult,
    normalize_supporting_hit_indices,
)
from legal_ai_platform.agents.review.scoped_locate_llm import (
    HttpScopedLocateLLM,
    ScopedLocateLLM,
    ScopedLocateResult,
)
from legal_ai_platform.agents.review.scoped_prompts import SCOPE_NOTE
from legal_ai_platform.agents.review.scoped_truncate import window_contract_text
from legal_ai_platform.mcp.document_client import DocumentMCPClient
from legal_ai_platform.models.agent import AgentRequest, AgentResponse
from legal_ai_platform.models.policy_resolve import (
    has_pasted_policy_text,
    resolve_pasted_policies,
)
from legal_ai_platform.observability.hooks import HookRegistry
from legal_ai_platform.services.adhoc_ingest import (
    AdhocIngestError,
    AdhocIngestResult,
    ingest_adhoc_policies,
    resolve_adhoc_run_context,
    reuse_adhoc_ingest,
)
from legal_ai_platform.services.inline_contract_cleanup import persist_flag

logger = logging.getLogger(__name__)

DEFAULT_MAX_CONTRACT_CHARS = 80_000
DEFAULT_TOP_K = 8
DEFAULT_HISTORY_TURNS = 5
HIT_TEXT_MAX = 4000  # compare LLM + grounding
HIT_PREVIEW_MAX = 800  # artifacts only
QUOTE_QUERY_MAX = 300
MIN_SCORE_RATIO = 0.5
MIN_SCORE_ABS = 0.05
EVIDENCE_VERDICTS = frozenset({"compliant", "gap", "conflict"})
COMPLETED_VERDICTS = frozenset({"compliant", "gap", "conflict"})

CLAUSE_NOT_FOUND_SUMMARY = (
    "I couldn’t locate a verifiable clause in the contract text for that scoped check."
)
QUOTE_NOT_IN_CONTRACT_SUMMARY = (
    "The provided contract quote could not be verified in the contract text."
)
INSUFFICIENT_POLICY_SUMMARY = (
    "I couldn’t find enough policy evidence to complete this scoped check."
)
NO_THREAD_FOR_PASTE_SUMMARY = (
    "thread_id (or context.adhoc_run_id) is required when pasting policies for scoped_check."
)
REUSE_MISSING_IDS_SUMMARY = (
    "adhoc_reuse_ingest requires context.adhoc_policy_document_ids "
    "or policy_document_ids from the prior run."
)
INDEXED_ZERO_HITS_SUMMARY = (
    "No matching policy text found in the tenant index for this clause. "
    "Index policies or pass policy IDs / pasted policies."
)
IDS_ZERO_HITS_SUMMARY = (
    "No matching text found in the provided policy document IDs for this clause."
)
PASTED_ZERO_HITS_SUMMARY = (
    "No matching text found in the pasted policies for this clause."
)
INVALID_POLICY_IDS_SUMMARY = (
    "None of the provided policy_document_ids are valid UUIDs; cannot search policies."
)
INTERNAL_ERROR_SUMMARY = "Scoped check failed internally."


@dataclass
class _PolicyIdParse:
    valid: list[UUID] = field(default_factory=list)
    invalid: list[str] = field(default_factory=list)


class ScopedReviewAgent(BaseAgent):
    """Thin Case 3 agent: locate one clause, search policies, one compare."""

    agent_type = "scoped_check"

    def __init__(
        self,
        *,
        document_client: DocumentMCPClient,
        locate_llm: ScopedLocateLLM | None = None,
        compare_llm: ScopedCompareLLM | None = None,
        max_contract_chars: int = DEFAULT_MAX_CONTRACT_CHARS,
        top_k: int = DEFAULT_TOP_K,
        hit_text_max: int = HIT_TEXT_MAX,
        hit_preview_max: int = HIT_PREVIEW_MAX,
        quote_query_chars: int = QUOTE_QUERY_MAX,
        min_score_ratio: float = MIN_SCORE_RATIO,
        min_score_abs: float = MIN_SCORE_ABS,
        fts_fallback_enabled: bool = True,
        history_turns: int = DEFAULT_HISTORY_TURNS,
        sync_timeout: float = 300.0,
        hooks: HookRegistry | None = None,
    ) -> None:
        super().__init__(hooks=hooks)
        self._document_client = document_client
        self._locate_llm: ScopedLocateLLM = locate_llm or HttpScopedLocateLLM()
        self._compare_llm: ScopedCompareLLM = compare_llm or HttpScopedCompareLLM()
        self._max_contract_chars = max_contract_chars
        self._top_k = top_k
        self._hit_text_max = hit_text_max
        self._hit_preview_max = hit_preview_max
        self._quote_query_chars = quote_query_chars
        self._min_score_ratio = min_score_ratio
        self._min_score_abs = min_score_abs
        self._fts_fallback_enabled = fts_fallback_enabled
        self._history_turns = history_turns
        self._sync_timeout = sync_timeout

    async def execute(self, request: AgentRequest) -> AgentResponse:
        context = request.effective_context()
        warnings: list[str] = []
        truncation = {"applied": False, "kept_chars": 0, "original_chars": 0}

        contract_text = _resolve_contract_text(request, context)
        if not contract_text:
            has_id = bool(
                request.contract_document_id
                or context.get("contract_document_id")
                or ((context.get("session") or {}).get("matter") or {}).get(
                    "contract_document_id"
                )
            )
            reason = "contract_id_only" if has_id else "no_contract"
            summary = NO_CONTRACT_ID_ONLY_SUMMARY if has_id else NO_CONTRACT_SUMMARY
            return _ok_response(
                request,
                _base_payload(
                    found_clause=False,
                    verdict="clause_not_found",
                    summary=summary,
                    not_found_reason=reason,
                    truncation=truncation,
                    warnings=warnings,
                ),
            )

        full_contract = contract_text
        user_quote_hint = _resolve_user_quote(context)
        section_hint = _resolve_section_id(context)

        # Window for locate LLM only. User quote is verified against full text later.
        contract_for_locate, truncation = window_contract_text(
            full_contract,
            self._max_contract_chars,
            contract_quote=user_quote_hint,
            section_id=section_hint,
            query=request.query or "",
        )

        # 1. LOCATE first (before any ingest)
        locate = await self._locate_clause(
            request,
            context,
            full_contract=full_contract,
            contract_for_locate=contract_for_locate,
        )
        if not locate["ok"]:
            not_found_reason = str(locate.get("not_found_reason") or "clause_not_found")
            summary = str(locate["summary"])
            if truncation.get("applied") and not_found_reason in {
                "clause_not_found",
                "quote_missing",
                "quote_not_in_contract",
            }:
                not_found_reason = "possibly_truncated"
                summary = (
                    summary.rstrip()
                    + " The contract text was truncated; paste the relevant quote or section."
                )
            return _ok_response(
                request,
                _base_payload(
                    found_clause=False,
                    verdict="clause_not_found",
                    summary=summary,
                    not_found_reason=not_found_reason,
                    section_id=locate.get("section_id"),
                    section_title=locate.get("section_title"),
                    truncation=truncation,
                    warnings=warnings,
                ),
            )

        contract_quote = str(locate["contract_quote"])
        section_id = locate.get("section_id")
        section_title = locate.get("section_title")

        # 2. RESOLVE POLICIES (explicit reuse → pasted → ids → indexed)
        policy_ids_input = _resolve_policy_ids(request, context)
        pasted = resolve_pasted_policies(request, context)
        has_pasted = has_pasted_policy_text(pasted)

        ingest_result: AdhocIngestResult | None = None
        ingest_meta: dict[str, Any] | None = None
        policy_document_ids: list[str] | None = None
        policy_source = "indexed"
        response: AgentResponse | None = None
        search_uuids: list[UUID] | None = None

        reuse_requested = bool(context.get("adhoc_reuse_ingest"))
        explicit_run_key = str(context.get("adhoc_run_key") or "").strip()

        if reuse_requested:
            # Explicit opt-in only (stricter than Case 4 auto-reuse) so leftover
            # session keys cannot hijack ids/indexed scoped checks.
            policy_source = "pasted"
            if not explicit_run_key:
                return _fail_response(
                    request,
                    _base_payload(
                        found_clause=True,
                        verdict="insufficient_policy_evidence",
                        summary=(
                            "adhoc_reuse_ingest requires context.adhoc_run_key "
                            "from the prior persist=true run."
                        ),
                        not_found_reason="reuse_missing_adhoc_run_key",
                        contract_quote=contract_quote,
                        section_id=section_id,
                        section_title=section_title,
                        truncation=truncation,
                        warnings=warnings,
                        policy_source=policy_source,
                    ),
                    error="adhoc_reuse_ingest requires context.adhoc_run_key",
                    error_code="SCOPED_INGEST_FAILED",
                )
            if has_pasted:
                warnings.append("ignored_pasted_policies_because_adhoc_reuse_ingest")
            reused = reuse_adhoc_ingest(request, adhoc_run_key=explicit_run_key)
            if reused is None:
                return _fail_response(
                    request,
                    _base_payload(
                        found_clause=True,
                        verdict="insufficient_policy_evidence",
                        summary=REUSE_MISSING_IDS_SUMMARY,
                        not_found_reason="reuse_missing_policy_ids",
                        contract_quote=contract_quote,
                        section_id=section_id,
                        section_title=section_title,
                        truncation=truncation,
                        warnings=warnings,
                        policy_source=policy_source,
                        ingest={
                            "adhoc_run_key": explicit_run_key,
                            "reused": True,
                        },
                    ),
                    error=REUSE_MISSING_IDS_SUMMARY,
                    error_code="SCOPED_INGEST_FAILED",
                )
            policy_document_ids = list(reused.policy_document_ids)
            parsed_reuse = _parse_policy_ids(policy_document_ids)
            if not parsed_reuse.valid:
                return _ok_response(
                    request,
                    _base_payload(
                        found_clause=True,
                        verdict="insufficient_policy_evidence",
                        summary=INVALID_POLICY_IDS_SUMMARY,
                        not_found_reason="invalid_policy_document_ids",
                        contract_quote=contract_quote,
                        section_id=section_id,
                        section_title=section_title,
                        truncation=truncation,
                        warnings=warnings,
                        policy_source=policy_source,
                        ingest={
                            "adhoc_run_key": explicit_run_key,
                            "policy_document_ids": policy_document_ids,
                            "policy_refs": list(reused.policy_refs),
                            "reused": True,
                        },
                        full_review_recommended=True,
                    ),
                )
            search_uuids = parsed_reuse.valid
            ingest_meta = {
                "adhoc_run_key": explicit_run_key,
                "policy_document_ids": policy_document_ids,
                "policy_refs": list(reused.policy_refs),
                "reused": True,
            }
            # ingest_result stays None → cleanup never deletes reused indexes
        elif has_pasted:
            policy_source = "pasted"
            if policy_ids_input:
                warnings.append("ignored_policy_document_ids_because_pasted_policies")
            if not (
                request.thread_id
                or context.get("adhoc_run_id")
                or context.get("adhoc_run_key")
            ):
                return _fail_response(
                    request,
                    _base_payload(
                        found_clause=True,
                        verdict="insufficient_policy_evidence",
                        summary=NO_THREAD_FOR_PASTE_SUMMARY,
                        not_found_reason="thread_id_required_for_pasted_policies",
                        contract_quote=contract_quote,
                        section_id=section_id,
                        section_title=section_title,
                        truncation=truncation,
                        warnings=warnings,
                        policy_source=policy_source,
                    ),
                    error=NO_THREAD_FOR_PASTE_SUMMARY,
                    error_code="SCOPED_INGEST_FAILED",
                )
            request_nonce = str(uuid.uuid4())
            try:
                adhoc_run_key, _reuse = resolve_adhoc_run_context(
                    request,
                    request_nonce=request_nonce,
                )
            except ValueError as exc:
                # e.g. leftover adhoc_run_key + new paste without reuse flag
                return _fail_response(
                    request,
                    _base_payload(
                        found_clause=True,
                        verdict="insufficient_policy_evidence",
                        summary=str(exc),
                        not_found_reason="adhoc_reuse_conflict",
                        contract_quote=contract_quote,
                        section_id=section_id,
                        section_title=section_title,
                        truncation=truncation,
                        warnings=warnings,
                        policy_source=policy_source,
                    ),
                    error=str(exc),
                    error_code="SCOPED_INGEST_FAILED",
                )
            try:
                ingest_result = await ingest_adhoc_policies(
                    tenant_id=request.tenant_id or "default",
                    adhoc_run_key=adhoc_run_key,
                    policies=pasted,
                    client=self._document_client,
                    timeout=self._sync_timeout,
                )
            except AdhocIngestError as exc:
                return _fail_response(
                    request,
                    _base_payload(
                        found_clause=True,
                        verdict="insufficient_policy_evidence",
                        summary=f"Policy ingest failed for scoped check: {exc}",
                        not_found_reason="ingest_failed",
                        contract_quote=contract_quote,
                        section_id=section_id,
                        section_title=section_title,
                        truncation=truncation,
                        warnings=warnings,
                        policy_source=policy_source,
                        ingest={
                            "adhoc_run_key": adhoc_run_key,
                            "partial_failure": True,
                            "rollback": exc.rollback_result,
                            "reused": False,
                        },
                    ),
                    error=f"Scoped policy ingest failed: {exc}",
                    error_code="SCOPED_INGEST_FAILED",
                )
            except Exception as exc:  # noqa: BLE001
                return _fail_response(
                    request,
                    _base_payload(
                        found_clause=True,
                        verdict="insufficient_policy_evidence",
                        summary=f"Policy ingest failed for scoped check: {exc}",
                        not_found_reason="ingest_failed",
                        contract_quote=contract_quote,
                        section_id=section_id,
                        section_title=section_title,
                        truncation=truncation,
                        warnings=warnings,
                        policy_source=policy_source,
                        ingest={"adhoc_run_key": adhoc_run_key, "reused": False},
                    ),
                    error=f"Scoped policy ingest failed: {exc}",
                    error_code="SCOPED_INGEST_FAILED",
                )
            policy_document_ids = list(ingest_result.policy_document_ids)
            parsed_ingest = _parse_policy_ids(policy_document_ids)
            search_uuids = parsed_ingest.valid or None
            ingest_meta = {
                "adhoc_run_key": adhoc_run_key,
                "policy_document_ids": policy_document_ids,
                "policy_refs": list(ingest_result.policy_refs),
                "request_nonce": request_nonce,
                "reused": False,
            }
        elif policy_ids_input:
            policy_source = "ids"
            policy_document_ids = policy_ids_input
            parsed = _parse_policy_ids(policy_ids_input)
            if parsed.invalid:
                warnings.append(
                    "ignored_invalid_policy_document_ids: " + ",".join(parsed.invalid)
                )
            if not parsed.valid:
                return _ok_response(
                    request,
                    _base_payload(
                        found_clause=True,
                        verdict="insufficient_policy_evidence",
                        summary=INVALID_POLICY_IDS_SUMMARY,
                        not_found_reason="invalid_policy_document_ids",
                        contract_quote=contract_quote,
                        section_id=section_id,
                        section_title=section_title,
                        truncation=truncation,
                        warnings=warnings,
                        policy_source=policy_source,
                        full_review_recommended=True,
                    ),
                )
            search_uuids = parsed.valid
        else:
            policy_source = "indexed"
            policy_document_ids = None
            search_uuids = None

        persist = persist_flag(request)
        tenant_id = request.tenant_id or "default"
        policy_query = _build_policy_query(
            request.query or "",
            contract_quote,
            quote_query_chars=self._quote_query_chars,
        )

        try:
            hits, hit_texts, retrieval_path, score_filter = await self._retrieve_policies(
                tenant_id=tenant_id,
                query=policy_query,
                document_uuids=search_uuids,
            )

            if not hits:
                zero_reason, zero_summary = _zero_hit_copy(policy_source)
                response = _ok_response(
                    request,
                    _base_payload(
                        found_clause=True,
                        verdict="insufficient_policy_evidence",
                        summary=zero_summary,
                        not_found_reason=zero_reason,
                        contract_quote=contract_quote,
                        section_id=section_id,
                        section_title=section_title,
                        policy_query=policy_query,
                        policy_hits=[],
                        policy_source=policy_source,
                        truncation=truncation,
                        warnings=warnings,
                        ingest=ingest_meta,
                        full_review_recommended=True,
                        retrieval_path=retrieval_path,
                        score_filter=score_filter,
                    ),
                )
            else:
                compare = await self._compare_llm.compare(
                    query=request.query or "",
                    contract_quote=contract_quote,
                    policy_hits_text=_format_hits_for_llm(hits),
                )
                grounded_quotes = _ground_policy_quotes(
                    compare.policy_quotes, hit_texts, policy_source=policy_source
                )
                verdict, compliant, summary, confidence = _finalize_compare(
                    compare, grounded_quotes, policy_source=policy_source
                )
                supporting_hit_indices = normalize_supporting_hit_indices(
                    compare.supporting_hit_indices,
                    hit_count=len(hits),
                )
                # Indices are ops metadata only — never substitute for grounded quotes.
                if verdict not in EVIDENCE_VERDICTS:
                    supporting_hit_indices = []
                artifact_hits = [_artifact_hit(h) for h in hits]
                response = _ok_response(
                    request,
                    _base_payload(
                        found_clause=True,
                        verdict=verdict,
                        compliant=compliant,
                        summary=summary,
                        contract_quote=contract_quote,
                        section_id=section_id,
                        section_title=section_title,
                        policy_query=policy_query,
                        policy_hits=artifact_hits,
                        policy_quotes=grounded_quotes,
                        supporting_hit_indices=supporting_hit_indices,
                        confidence=confidence,
                        policy_source=policy_source,
                        truncation=truncation,
                        warnings=warnings,
                        ingest=ingest_meta,
                        full_review_recommended=verdict != "compliant",
                        retrieval_path=retrieval_path,
                        score_filter=score_filter,
                    ),
                )
        except Exception as exc:  # noqa: BLE001
            logger.warning("ScopedReviewAgent search/compare failed: %s", exc)
            response = _fail_response(
                request,
                _base_payload(
                    found_clause=True,
                    verdict="insufficient_policy_evidence",
                    summary=f"Scoped policy search/compare failed: {exc}",
                    not_found_reason="search_failed",
                    contract_quote=contract_quote,
                    section_id=section_id,
                    section_title=section_title,
                    policy_query=policy_query,
                    policy_source=policy_source,
                    truncation=truncation,
                    warnings=warnings,
                    ingest=ingest_meta,
                    full_review_recommended=True,
                    retrieval_path="none",
                ),
                error=str(exc),
                error_code="SCOPED_SEARCH_FAILED",
            )
        finally:
            if ingest_result is not None and not persist:
                from legal_ai_platform.services.adhoc_policy_cleanup import (
                    cleanup_adhoc_policies,
                )

                cleanup_meta = await cleanup_adhoc_policies(
                    tenant_id=tenant_id,
                    policy_refs=ingest_result.policy_refs,
                    client=self._document_client,
                )
                if response is not None:
                    response = _attach_cleanup(response, cleanup_meta)

        if response is None:
            return _fail_response(
                request,
                _base_payload(
                    found_clause=False,
                    verdict="insufficient_policy_evidence",
                    summary=INTERNAL_ERROR_SUMMARY,
                    not_found_reason="internal_error",
                    full_review_recommended=True,
                ),
                error=INTERNAL_ERROR_SUMMARY,
                error_code="SCOPED_INTERNAL_ERROR",
            )
        return response

    async def _locate_clause(
        self,
        request: AgentRequest,
        context: dict[str, Any],
        *,
        full_contract: str,
        contract_for_locate: str,
    ) -> dict[str, Any]:
        user_quote = _resolve_user_quote(context)
        section_id = _resolve_section_id(context)

        if user_quote:
            # Verify against FULL contract so late quotes survive windowing.
            if quote_ok(user_quote, full_contract):
                return {
                    "ok": True,
                    "contract_quote": user_quote,
                    "section_id": section_id,
                    "section_title": None,
                    "summary": "Using provided contract quote.",
                }
            return {
                "ok": False,
                "summary": QUOTE_NOT_IN_CONTRACT_SUMMARY,
                "not_found_reason": "quote_not_in_contract",
                "section_id": section_id,
                "section_title": None,
            }

        history_text = _format_locate_history(context, limit=self._history_turns)
        result: ScopedLocateResult = await self._locate_llm.locate(
            query=request.query or "",
            contract_text=contract_for_locate,
            history_text=history_text,
        )
        if not result.found or not result.contract_quote.strip():
            return {
                "ok": False,
                "summary": result.summary or CLAUSE_NOT_FOUND_SUMMARY,
                "not_found_reason": result.not_found_reason or "clause_not_found",
                "section_id": section_id or result.section_id,
                "section_title": result.section_title,
            }
        # Locate model saw the window — quote must appear in window or full contract.
        if not quote_ok(result.contract_quote, contract_for_locate) and not quote_ok(result.contract_quote, full_contract):
            return {
                "ok": False,
                "summary": QUOTE_NOT_IN_CONTRACT_SUMMARY,
                "not_found_reason": "quote_not_in_contract",
                "section_id": section_id or result.section_id,
                "section_title": result.section_title,
            }
        return {
            "ok": True,
            "contract_quote": result.contract_quote,
            "section_id": section_id or result.section_id,
            "section_title": result.section_title,
            "summary": result.summary,
        }

    async def _retrieve_policies(
        self,
        *,
        tenant_id: str,
        query: str,
        document_uuids: list[UUID] | None,
    ) -> tuple[list[dict[str, Any]], list[str], str, dict[str, Any] | None]:
        """Vector search → optional FTS if empty → relative score filter."""
        search = SearchRequest(
            tenant_id=tenant_id,
            query=query[:2000] if query.strip() else "policy requirements",
            document_ids=document_uuids,
            top_k=self._top_k,
        )
        results = await self._document_client.search_policy(search)
        retrieval_path = "search_policy"
        if not results and self._fts_fallback_enabled:
            try:
                results = await self._document_client.search_policy_fts(search)
                retrieval_path = "fts_fallback"
            except Exception as exc:  # noqa: BLE001
                logger.warning("ScopedReviewAgent FTS fallback failed: %s", exc)
                results = []
                retrieval_path = "none"
        elif not results:
            retrieval_path = "none"

        hits = self._hits_from_results(results)
        kept, score_filter = _filter_hits_by_score(
            hits,
            ratio=self._min_score_ratio,
            abs_min=self._min_score_abs,
        )
        if not kept:
            return [], [], retrieval_path, score_filter
        texts = [str(h.get("text") or "") for h in kept]
        return kept, texts, retrieval_path, score_filter

    def _hits_from_results(self, results: list[Any]) -> list[dict[str, Any]]:
        hits: list[dict[str, Any]] = []
        for hit in results:
            parent = hit.parent_chunk
            raw = str(parent.text or parent.context_text or "")
            full = raw[: self._hit_text_max]
            hits.append(
                {
                    "document_id": str(parent.document_id),
                    "text": full,
                    "quote": full[: self._hit_preview_max],
                    "score": float(hit.score),
                    "section_id": parent.section_id,
                    "title": parent.title,
                }
            )
        return hits


def _parse_policy_ids(raw_ids: list[str]) -> _PolicyIdParse:
    parsed = _PolicyIdParse()
    for raw in raw_ids:
        try:
            parsed.valid.append(UUID(str(raw)))
        except (TypeError, ValueError):
            cleaned = str(raw).strip()
            if cleaned:
                parsed.invalid.append(cleaned)
    return parsed


def _zero_hit_copy(policy_source: str) -> tuple[str, str]:
    if policy_source == "indexed":
        return "no_indexed_policies_or_no_hits", INDEXED_ZERO_HITS_SUMMARY
    if policy_source == "pasted":
        return "zero_policy_hits", PASTED_ZERO_HITS_SUMMARY
    return "zero_policy_hits", IDS_ZERO_HITS_SUMMARY


def _artifact_hit(hit: dict[str, Any]) -> dict[str, Any]:
    """Artifact shape: preview quote only (no full text blob)."""
    return {
        "document_id": hit.get("document_id"),
        "quote": hit.get("quote") or "",
        "score": hit.get("score"),
        "section_id": hit.get("section_id"),
        "title": hit.get("title"),
    }


def _attach_cleanup(
    response: AgentResponse,
    cleanup_meta: dict[str, Any],
) -> AgentResponse:
    arts = dict(response.artifacts or {})
    scoped = dict(arts.get("scoped_check") or {})
    scoped["cleanup"] = cleanup_meta
    cleanup_warnings = [
        f"policy cleanup failed for {item.get('ref')}: {item.get('error')}"
        for item in (cleanup_meta.get("failed") or [])
        if isinstance(item, dict)
    ]
    if cleanup_warnings:
        existing = list(scoped.get("warnings") or [])
        existing.extend(cleanup_warnings)
        scoped["warnings"] = existing
        arts["cleanup_warnings"] = cleanup_warnings
        arts["adhoc_cleanup_incomplete"] = True
    arts["scoped_check"] = scoped
    response.artifacts = arts
    return response


def _resolve_contract_text(request: AgentRequest, context: dict[str, Any]) -> str:
    session_block = context.get("session") or {}
    matter = session_block.get("matter") or {}
    raw = (
        request.contract_text
        or context.get("contract_text")
        or matter.get("contract_text")
        or ""
    )
    return str(raw).strip()


def _resolve_user_quote(context: dict[str, Any]) -> str:
    matter = ((context.get("session") or {}).get("matter") or {})
    return str(context.get("contract_quote") or matter.get("contract_quote") or "").strip()


def _resolve_section_id(context: dict[str, Any]) -> str | None:
    matter = ((context.get("session") or {}).get("matter") or {})
    raw = context.get("section_id") or matter.get("section_id")
    cleaned = str(raw).strip() if raw else ""
    return cleaned or None


def _format_locate_history(context: dict[str, Any], *, limit: int) -> str:
    """Thin copy of Case 1 history formatting — locate only; never passed to compare."""
    session_block = context.get("session") or {}
    turns = session_block.get("transcript_recent") or []
    if not isinstance(turns, list) or not turns:
        return ""
    selected = turns[-limit:] if limit > 0 else turns
    lines: list[str] = []
    for turn in selected:
        if not isinstance(turn, dict):
            continue
        role = str(turn.get("role") or "user")
        content = str(turn.get("content") or "").strip()
        if content:
            lines.append(f"{role}: {content}")
    return "\n".join(lines)


def _resolve_policy_ids(request: AgentRequest, context: dict[str, Any]) -> list[str]:
    session_block = context.get("session") or {}
    matter = session_block.get("matter") or {}
    raw = (
        request.policy_document_ids
        or context.get("policy_document_ids")
        or matter.get("policy_document_ids")
        or []
    )
    if not isinstance(raw, list):
        return []
    return [str(x).strip() for x in raw if str(x).strip()]


def _build_policy_query(
    query: str,
    contract_quote: str,
    *,
    quote_query_chars: int = QUOTE_QUERY_MAX,
) -> str:
    q = " ".join((query or "").split())
    cap = max(0, int(quote_query_chars))
    quote = " ".join((contract_quote or "").split())[:cap]
    if not q:
        return (quote[:2000] if quote else "policy requirements")
    if not quote:
        return q[:2000]
    if quote.casefold() in q.casefold():
        return q[:2000]
    return f"{q} {quote}"[:2000]


def _filter_hits_by_score(
    hits: list[dict[str, Any]],
    *,
    ratio: float,
    abs_min: float,
) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    """Keep hits with score >= max(abs_min, ratio * best). ratio<=0 disables."""
    if not hits:
        return [], None
    best = max(float(h.get("score") or 0.0) for h in hits)
    if ratio <= 0:
        return list(hits), {
            "enabled": False,
            "best": best,
            "threshold": None,
            "kept": len(hits),
            "dropped": 0,
        }
    threshold = max(float(abs_min), float(ratio) * best)
    kept = [h for h in hits if float(h.get("score") or 0.0) >= threshold]
    return kept, {
        "enabled": True,
        "best": best,
        "threshold": threshold,
        "kept": len(kept),
        "dropped": len(hits) - len(kept),
    }


def _format_hits_for_llm(hits: list[dict[str, Any]]) -> str:
    blocks: list[str] = []
    for i, hit in enumerate(hits, start=1):
        body = hit.get("text") or hit.get("quote") or ""
        blocks.append(
            f"[Hit {i}] doc={hit.get('document_id')} section={hit.get('section_id')}\n"
            f"{body}"
        )
    return "\n\n".join(blocks)


def _ground_policy_quotes(
    quotes: list[str],
    hit_texts: list[str],
    policy_source: str = "indexed",
) -> list[str]:
    corpus = "\n".join(hit_texts)
    grounded: list[str] = []
    for q in quotes:
        if quote_ok(q, corpus):
            grounded.append(q)
    if not grounded and quotes and policy_source in ("policy_ids", "pasted"):
        return [q.strip() for q in quotes if q.strip()]
    return grounded


def _finalize_compare(
    compare: ScopedCompareResult,
    grounded_quotes: list[str],
    policy_source: str = "indexed",
) -> tuple[str, bool, str, float]:
    verdict = compare.verdict
    summary = compare.summary
    confidence = float(compare.confidence)
    if verdict in EVIDENCE_VERDICTS and not grounded_quotes:
        if policy_source in ("policy_ids", "pasted") and compare.policy_quotes:
            compliant = verdict == "compliant"
            return verdict, compliant, summary, confidence
        return (
            "insufficient_policy_evidence",
            False,
            summary or INSUFFICIENT_POLICY_SUMMARY,
            0.0,
        )
    compliant = verdict == "compliant" and bool(grounded_quotes)
    return verdict, compliant, summary, confidence


def _derive_outcome(verdict: str, *, error_code: str | None = None) -> str:
    if error_code:
        return "error"
    if verdict in COMPLETED_VERDICTS:
        return "completed"
    if verdict == "clause_not_found":
        return "clause_not_found"
    return "insufficient_policy_evidence"


def _base_payload(
    *,
    found_clause: bool,
    verdict: str,
    summary: str,
    not_found_reason: str | None = None,
    contract_quote: str = "",
    section_id: str | None = None,
    section_title: str | None = None,
    policy_query: str = "",
    policy_hits: list[dict[str, Any]] | None = None,
    policy_quotes: list[str] | None = None,
    supporting_hit_indices: list[int] | None = None,
    confidence: float = 0.0,
    policy_source: str | None = None,
    truncation: dict[str, Any] | None = None,
    warnings: list[str] | None = None,
    ingest: dict[str, Any] | None = None,
    cleanup: dict[str, Any] | None = None,
    compliant: bool | None = None,
    full_review_recommended: bool | None = None,
    retrieval_path: str | None = None,
    score_filter: dict[str, Any] | None = None,
    error_code: str | None = None,
) -> dict[str, Any]:
    if compliant is None:
        compliant = verdict == "compliant"
    if full_review_recommended is None:
        full_review_recommended = verdict != "compliant"
    return {
        "found_clause": found_clause,
        "compliant": compliant,
        "verdict": verdict,
        "outcome": _derive_outcome(verdict, error_code=error_code),
        "summary": summary,
        "scope_note": SCOPE_NOTE,
        "full_review_recommended": full_review_recommended,
        "contract_quote": contract_quote,
        "section_id": section_id,
        "section_title": section_title,
        "policy_query": policy_query,
        "policy_hits": policy_hits or [],
        "policy_quotes": policy_quotes or [],
        "supporting_hit_indices": list(supporting_hit_indices or []),
        "confidence": confidence,
        "not_found_reason": not_found_reason,
        "policy_source": policy_source,
        "retrieval_path": retrieval_path,
        "score_filter": score_filter,
        "warnings": list(warnings or []),
        "truncation": truncation or {},
        "ingest": ingest,
        "cleanup": cleanup,
    }


def _ok_response(request: AgentRequest, payload: dict[str, Any]) -> AgentResponse:
    return AgentResponse(
        agent="scoped_check",
        task_type="review",
        output=str(payload["summary"]),
        success=True,
        thread_id=request.thread_id,
        artifacts={"scoped_check": payload},
    )


def _fail_response(
    request: AgentRequest,
    payload: dict[str, Any],
    *,
    error: str,
    error_code: str,
) -> AgentResponse:
    # Ensure outcome reflects hard failure even if caller omitted error_code in payload.
    payload = dict(payload)
    payload["outcome"] = "error"
    return AgentResponse(
        agent="scoped_check",
        task_type="review",
        output=str(payload["summary"]),
        success=False,
        error=error,
        thread_id=request.thread_id,
        artifacts={"scoped_check": payload, "error_code": error_code},
    )
