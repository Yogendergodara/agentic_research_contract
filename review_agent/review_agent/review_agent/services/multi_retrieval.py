"""High-recall multi-path policy retrieval per contract section."""

from __future__ import annotations

import asyncio
import logging
from typing import Any
from uuid import UUID

from document_core.config import get_settings as get_core_settings
from document_core.schemas.chunk import DocumentKind, IndexedChunk, RetrievalHit, SearchRequest
from document_core.schemas.taxonomy import normalize_categories
from document_core.search.reranker import rerank_hits
from document_core.services.search import count_parent_category_hits
from review_agent.clients.document_client import DocumentMCPClient
from review_agent.config import ReviewSettings, get_settings
from review_agent.schemas.section_classify import SectionCategoryResult
from review_agent.schemas.section_retrieval import SectionRetrievalBundle
from review_agent.services.async_limits import gather_limited
from review_agent.services.mcp_search_cache import (
    get_cached_hits,
    make_search_cache_key,
    set_cached_hits,
)
from review_agent.services.named_policy_routing import (
    extract_named_policy_title_keys,
    resolve_named_policy_doc_ids,
)
from review_agent.services.policy_coverage import (
    catalog_doc_categories,
    filter_doc_ids_by_category_overlap,
)
from review_agent.services.retrieval_relevance import (
    filter_hits_by_relevance,
    is_incompatible_hit,
    relevance_filter_kwargs,
)
from review_agent.services.section_classifier import classify_section_policies
from review_agent.services.section_query_builder import (
    PhaseBEvalArmUnsafe,
    assert_phase_b_eval_arm_safe,
    build_compact_concept_query,
    is_title_heavy_query,
)

logger = logging.getLogger(__name__)


def _conditional_fts_active(
    tenant_id: str,
    categories: list[str],
    cfg: ReviewSettings,
) -> bool:
    """Return true only for an explicitly allowlisted section-retrieval pilot."""
    if not cfg.retrieval_skip_fts_when_dense_meta_ok or not categories:
        return False
    allow = {
        item.strip()
        for item in (cfg.retrieval_skip_fts_tenant_allowlist or "").split(",")
        if item.strip()
    }
    return bool(allow) and tenant_id in allow


def _dense_meta_adequacy(
    hits: list[RetrievalHit],
    *,
    cfg: ReviewSettings,
    filter_doc_ids: list[UUID] | None,
) -> tuple[bool, str, int]:
    """Assess the first pass using existing evidence floors, without lowering them."""
    hit_count = len(hits)
    unique_docs = len({str(hit.parent_chunk.document_id) for hit in hits})
    if hit_count < max(1, int(cfg.evidence_min_hits)):
        return False, "insufficient_hits", unique_docs
    max_score = max((float(hit.score) for hit in hits), default=0.0)
    if max_score < float(cfg.evidence_min_score):
        return False, "low_score", unique_docs

    max_possible_docs = len({str(doc_id) for doc_id in (filter_doc_ids or [])})
    diversity_floor = min(2, max(1, int(cfg.compare_max_policy_hits)))
    if max_possible_docs:
        diversity_floor = min(diversity_floor, max_possible_docs)
    if unique_docs < diversity_floor:
        return False, "low_document_diversity", unique_docs
    return True, "dense_meta_adequate", unique_docs


async def _run_search_paths(
    dense_coro,
    fts_coro,
    meta_coro,
    *,
    path_concurrency: int,
) -> tuple[list[RetrievalHit], list[RetrievalHit], list[RetrievalHit]]:
    """Run recall/fts/categories with a fanout cap (1=serial — avoids MCP stampede)."""
    limit = max(1, min(3, int(path_concurrency)))
    coros = (dense_coro, fts_coro, meta_coro)
    if limit >= 3:
        dense_hits, fts_hits, meta_hits = await asyncio.gather(*coros)
        return dense_hits, fts_hits, meta_hits
    results = await gather_limited(coros, limit=limit)
    for item in results:
        if isinstance(item, BaseException):
            raise item
    dense_hits, fts_hits, meta_hits = results  # type: ignore[misc]
    return dense_hits, fts_hits, meta_hits


def _normalize_path_scores(hits: list[RetrievalHit]) -> list[RetrievalHit]:
    """Min-max normalize scores within a single retrieval path.

    Skips normalization for single-hit lists (no range to scale).
    """
    if len(hits) < 2:
        return hits
    scores = [h.score for h in hits]
    lo, hi = min(scores), max(scores)
    span = hi - lo or 1.0
    return [
        h.model_copy(update={"score": (h.score - lo) / span})
        for h in hits
    ]


def _union_hits(
    *hit_lists: list[RetrievalHit],
    paths: dict[str, int],
) -> list[RetrievalHit]:
    merged: dict[str, RetrievalHit] = {}
    for hits in hit_lists:
        for hit in hits:
            key = hit.parent_chunk.chunk_id
            existing = merged.get(key)
            if existing is None or hit.score > existing.score:
                merged[key] = hit
            elif hit.score == existing.score:
                for cid in hit.matched_child_ids:
                    if cid not in existing.matched_child_ids:
                        existing.matched_child_ids.append(cid)
    ordered = sorted(merged.values(), key=lambda h: h.score, reverse=True)
    paths["union_count"] = len(ordered)
    return ordered


def _diverse_top_k(
    hits: list[RetrievalHit],
    top_k: int,
    *,
    max_per_document: int = 3,
) -> list[RetrievalHit]:
    """Cap hits per document_id to enforce diversity before rerank."""
    doc_count: dict[str, int] = {}
    selected: list[RetrievalHit] = []
    for hit in sorted(hits, key=lambda h: h.score, reverse=True):
        doc_id = str(hit.parent_chunk.document_id)
        if doc_count.get(doc_id, 0) >= max_per_document:
            continue
        doc_count[doc_id] = doc_count.get(doc_id, 0) + 1
        selected.append(hit)
        if len(selected) >= top_k:
            break
    return selected


def _parse_scope_ids(scope_document_ids: list[str] | None) -> set[str]:
    return {str(item).strip() for item in (scope_document_ids or []) if str(item).strip()}


def _is_general_only(categories: list[str]) -> bool:
    normalized = normalize_categories(categories)
    return not normalized or normalized == ["general"]


def _specific_categories_for_overlap(categories: list[str]) -> set[str]:
    from review_agent.services.retrieval_relevance import _specific_categories

    return _specific_categories(categories)


def _section_meaning_query(section: IndexedChunk, cfg: ReviewSettings) -> str:
    """SR-01: dense/FTS query from section title + body (not first classify term only)."""
    title = (section.title or section.section_id or "").strip()
    body = (section.text or "").strip()
    cap = max(200, cfg.retrieval_section_query_max_chars)
    combined = f"{title}\n{body}" if title and body else (title or body)
    return combined[:cap].strip()


def _query_for_attempt(
    classification: SectionCategoryResult,
    section: IndexedChunk,
    attempt: int,
    *,
    contract_routing: dict[str, Any] | None = None,
    settings: ReviewSettings | None = None,
    llm_retrieval_queries: list[str] | None = None,
) -> tuple[str, list[str], bool, dict[str, Any]]:
    cfg = settings or get_settings()
    terms = classification.query_terms or []
    title = (section.title or section.section_id or "").strip()
    query_meta: dict[str, Any] = {}

    if attempt == 0:
        if (
            cfg.section_retrieval_llm_queries_from_extract
            and llm_retrieval_queries
        ):
            query = str(llm_retrieval_queries[0]).strip()
            if query:
                return (
                    query,
                    list(classification.categories),
                    True,
                    {
                        "query_builder": "extract_llm",
                        "section_retrieval_query_source": "extract_llm",
                        "extract_llm_query_count": len(llm_retrieval_queries),
                    },
                )
            query_meta["section_retrieval_llm_query_fallback"] = "empty_after_gate"
        if cfg.retrieval_compact_concept_query_enabled:
            query, builder_meta = build_compact_concept_query(section, classification, cfg)
            query_meta.update(builder_meta)
            query_meta.setdefault("section_retrieval_query_source", "compact_v1")
            return query, list(classification.categories), True, query_meta
        if cfg.retrieval_meaning_first_enabled:
            return (
                _section_meaning_query(section, cfg),
                list(classification.categories),
                True,
                {
                    "query_builder": "meaning_first",
                    "section_retrieval_query_source": "meaning_first",
                },
            )
        query = terms[0] if terms else title
        if _is_general_only(classification.categories) and contract_routing:
            topics = contract_routing.get("topics") or []
            title_lower = title.lower()
            for topic in topics:
                if isinstance(topic, str):
                    label = topic.strip()
                elif isinstance(topic, dict):
                    label = str(topic.get("label") or topic.get("topic") or "").strip()
                else:
                    label = str(topic).strip()
                if label and label.lower() in title_lower:
                    query = label
                    break
        return (
            query,
            list(classification.categories),
            True,
            {
                "query_builder": "ladder_term",
                "section_retrieval_query_source": "ladder_term",
            },
        )
    if attempt == 1:
        if len(terms) > 1:
            return terms[1], list(classification.categories), True, {"query_builder": "ladder_term"}
        if title:
            return title, list(classification.categories), True, {"query_builder": "ladder_title"}
        fallback = terms[0] if terms else title
        return (
            " ".join(fallback.split()[:3]),
            list(classification.categories),
            True,
            {"query_builder": "ladder_term"},
        )

    query = title or (terms[0] if terms else (section.section_id or ""))
    categories = list(classification.categories)
    if "general" not in categories:
        categories.append("general")
    return query, categories, False, {"query_builder": "ladder_broaden"}


def _resolve_fusion_weight(
    cfg: ReviewSettings,
    core,
    *,
    query: str,
    section_title: str,
    named_policy_doc_ids: list[str],
    query_builder: str | None,
) -> tuple[float, str]:
    """Return (fusion_weight, condition). Dynamic path only when flag ON."""
    default_weight = float(core.reranker_fusion_retrieval_weight)
    if not cfg.retrieval_dynamic_fusion_enabled:
        return default_weight, "default"
    if named_policy_doc_ids:
        return float(cfg.retrieval_fusion_named_policy_weight), "named_policy"
    if query_builder == "compact_v1" and is_title_heavy_query(section_title, query):
        return float(cfg.retrieval_fusion_title_heavy_weight), "title_heavy"
    return default_weight, "default"


async def _resolve_filter_document_ids(
    client: DocumentMCPClient,
    *,
    tenant_id: str,
    categories: list[str],
    contract_type: str | None,
    scope_document_ids: list[str] | None,
    category_hard_filter: bool,
    cfg: ReviewSettings,
    policy_catalog: list[dict] | None = None,
) -> tuple[list[UUID] | None, dict[str, Any]]:
    filter_meta: dict[str, Any] = {"category_hard_filter": category_hard_filter}
    scope_set = _parse_scope_ids(scope_document_ids)
    if scope_set:
        filter_meta["scope_document_ids"] = sorted(scope_set)

    category_ids: list[UUID] = []
    filter_categories = list(categories)
    if category_hard_filter and filter_categories and cfg.retrieval_use_categories_expanded:
        from document_core.services.category_expansion import expand_categories

        filter_categories = expand_categories(filter_categories, enabled=True)
        filter_meta["use_categories_expanded"] = True
        filter_meta["categories_before_expand"] = list(categories)
        filter_meta["categories_after_expand"] = list(filter_categories)
    elif category_hard_filter and filter_categories:
        filter_meta["use_categories_expanded"] = False

    if category_hard_filter and filter_categories:
        category_ids = await client.list_policy_ids_by_categories(
            tenant_id,
            filter_categories,
            contract_type=contract_type,
        )
        filter_meta["category_filter_document_ids"] = [str(doc_id) for doc_id in category_ids]

    if category_hard_filter and filter_categories and not category_ids:
        if cfg.retrieval_category_filter_fallback and _is_general_only(categories):
            filter_meta["category_filter_skipped"] = "no category matches"
            if scope_set:
                return [UUID(doc_id) for doc_id in scope_set], filter_meta
            return None, filter_meta
        if scope_set and (
            cfg.retrieval_category_filter_fallback
            or cfg.retrieval_scope_fallback_on_category_miss
        ):
            filter_meta["category_filter_skipped"] = "scope_fallback_on_category_miss"
            return [UUID(doc_id) for doc_id in scope_set], filter_meta
        filter_meta["skipped_reason"] = "no_indexed_playbook_for_categories"
        return [], filter_meta

    doc_ids = list(category_ids)
    if doc_ids and policy_catalog:
        catalog_cats = catalog_doc_categories(policy_catalog)
        specific = _specific_categories_for_overlap(categories)
        min_overlap = cfg.retrieval_category_min_overlap
        if min_overlap <= 0:
            min_overlap = 2 if len(specific) >= 2 else 1
        if specific:
            doc_ids = filter_doc_ids_by_category_overlap(
                doc_ids,
                section_categories=categories,
                catalog_categories=catalog_cats,
                min_overlap=min_overlap,
            )
            filter_meta["category_overlap_min"] = min_overlap
            filter_meta["category_overlap_doc_count"] = len(doc_ids)

    if scope_set:
        if doc_ids:
            doc_ids = [doc_id for doc_id in doc_ids if str(doc_id) in scope_set]
            if (
                not doc_ids
                and cfg.retrieval_category_filter_fallback
                and _is_general_only(categories)
            ):
                filter_meta["category_filter_skipped"] = "scope intersection empty"
                doc_ids = [UUID(doc_id) for doc_id in scope_set]
        elif cfg.retrieval_category_filter_fallback and _is_general_only(categories):
            doc_ids = [UUID(doc_id) for doc_id in scope_set]

    return doc_ids or None, filter_meta


async def retrieve_hybrid_attempt(
    client: DocumentMCPClient,
    *,
    tenant_id: str,
    query: str,
    categories: list[str],
    contract_type: str | None,
    policy_type: str | None,
    filter_doc_ids: list[UUID] | None,
    category_hard_filter: bool,
    attempt_index: int,
    cfg: ReviewSettings,
    core,
    fusion_retrieval_weight: float | None = None,
) -> tuple[list[RetrievalHit], dict[str, Any]]:
    recall_k = cfg.retrieval_recall_top_k
    if attempt_index == 1 and cfg.retrieval_broaden_on_retry:
        recall_k = min(int(recall_k * 1.5), 50)

    from review_agent.services.review_index_pin import pinned_index_generation

    request_kwargs: dict[str, Any] = {
        "tenant_id": tenant_id,
        "query": query,
        "kind": DocumentKind.POLICY,
        "contract_type": contract_type,
        "policy_type": policy_type,
        "top_k": recall_k,
        "expected_index_generation": pinned_index_generation(),
        "metadata": {
            "use_categories_expanded": bool(cfg.retrieval_use_categories_expanded),
            "categories": list(categories),
        },
    }
    if filter_doc_ids is not None:
        request_kwargs["document_ids"] = filter_doc_ids
    base = SearchRequest(**request_kwargs)

    step: dict[str, Any] = {
        "attempt": attempt_index,
        "query": query,
        "category_hard_filter": category_hard_filter,
        "filter_document_count": len(filter_doc_ids or []),
    }

    async def _cached_fetch(
        endpoint: str,
        categories_for_key: list[str],
        fetch,
        *,
        request: SearchRequest | None = None,
    ) -> list[RetrievalHit]:
        req = request or base
        if not cfg.mcp_search_cache_enabled:
            return await fetch()
        key = make_search_cache_key(endpoint, req, categories=categories_for_key)
        cached = get_cached_hits(key)
        if cached is not None:
            return cached
        hits = await fetch()
        set_cached_hits(key, hits)
        return hits

    async def dense_path() -> list[RetrievalHit]:
        async def _fetch() -> list[RetrievalHit]:
            return await client.search_policy_recall(base)

        hits = await _cached_fetch("recall", [], _fetch)
        step["dense_count"] = len(hits)
        return hits

    async def fts_path() -> list[RetrievalHit]:
        fts_request = base
        if cfg.retrieval_fts_compact_query_enabled:
            from review_agent.services.fts_query_compact import compact_fts_query

            compact_q = compact_fts_query(
                query,
                max_terms=cfg.retrieval_fts_compact_query_max_terms,
            )
            step["fts_compact_query_enabled"] = True
            step["fts_query"] = compact_q or query
            if compact_q and compact_q != query:
                fts_request = base.model_copy(update={"query": compact_q})
            else:
                step["fts_compact_query_fallback"] = "empty_or_unchanged"
        else:
            step["fts_compact_query_enabled"] = False

        async def _fetch() -> list[RetrievalHit]:
            return await client.search_policy_fts(fts_request)

        # Cache key must use the FTS request (compact query differs from dense/meta).
        hits = await _cached_fetch("fts", [], _fetch, request=fts_request)
        step["fts_count"] = len(hits)
        return hits

    async def meta_path() -> list[RetrievalHit]:
        if not categories:
            step["metadata_count"] = 0
            step["parent_category_hits"] = 0
            return []

        async def _fetch() -> list[RetrievalHit]:
            return await client.search_policy_by_categories(base, categories=categories)

        hits = await _cached_fetch("categories", categories, _fetch)
        step["metadata_count"] = len(hits)
        step["parent_category_hits"] = count_parent_category_hits(hits, categories)
        return hits

    path_concurrency = max(1, min(3, int(cfg.mcp_search_path_concurrency)))
    if _conditional_fts_active(tenant_id, categories, cfg):
        # Create only the coroutines we will await; this avoids leaks when FTS is skipped.
        first_pass = await gather_limited(
            (dense_path(), meta_path()),
            limit=min(2, path_concurrency),
        )
        for item in first_pass:
            if isinstance(item, BaseException):
                raise item
        dense_hits, meta_hits = first_pass  # type: ignore[misc]
        # Adequacy uses raw path scores (existing evidence floors), not min-max fusion scores.
        dense_meta = _union_hits(dense_hits, meta_hits, paths={})
        adequate, reason, unique_docs = _dense_meta_adequacy(
            dense_meta,
            cfg=cfg,
            filter_doc_ids=filter_doc_ids,
        )
        step["fts_conditional_enabled"] = True
        step["first_pass_union_count"] = len(dense_meta)
        step["first_pass_unique_docs"] = unique_docs
        if adequate:
            fts_hits = []
            step["fts_count"] = 0
            step["fts_skipped"] = True
            step["fts_skip_reason"] = reason
        else:
            fts_hits = await fts_path()
            step["fts_skipped"] = False
            step["fts_fallback_reason"] = reason
    else:
        dense_hits, fts_hits, meta_hits = await _run_search_paths(
            dense_path(),
            fts_path(),
            meta_path(),
            path_concurrency=path_concurrency,
        )
        step["fts_conditional_enabled"] = False
        step["fts_skipped"] = False
    step["search_path_concurrency"] = path_concurrency
    union = _union_hits(
        _normalize_path_scores(dense_hits),
        _normalize_path_scores(fts_hits),
        _normalize_path_scores(meta_hits),
        paths=step,
    )
    diverse = _diverse_top_k(
        union,
        top_k=cfg.retrieval_final_top_k * 2,
        max_per_document=cfg.retrieval_max_hits_per_document,
    )
    step["diverse_count"] = len(diverse)
    rerank_usage: dict[str, str] = {}
    weight = (
        float(fusion_retrieval_weight)
        if fusion_retrieval_weight is not None
        else float(core.reranker_fusion_retrieval_weight)
    )
    step["fusion_weight"] = weight
    reranked = rerank_hits(
        query,
        diverse,
        top_k=cfg.retrieval_final_top_k,
        enabled=core.reranker_enabled,
        backend=core.reranker_backend,
        max_passage_chars=core.reranker_max_passage_chars,
        fusion_retrieval_weight=weight,
        usage=rerank_usage,
    )
    step["reranker_backend"] = core.reranker_backend if core.reranker_enabled else "off"
    if rerank_usage.get("reranker_used"):
        step["reranker_used"] = rerank_usage["reranker_used"]
    step["final_count"] = len(reranked)
    return reranked, step


async def multi_retrieve_for_section(
    client: DocumentMCPClient,
    *,
    tenant_id: str,
    section: IndexedChunk,
    contract_type: str | None,
    policy_type: str | None,
    settings: ReviewSettings | None = None,
    classification: SectionCategoryResult | None = None,
    scope_document_ids: list[str] | None = None,
    contract_routing: dict[str, Any] | None = None,
    policy_catalog: list[dict] | None = None,
    llm_retrieval_queries: list[str] | None = None,
) -> SectionRetrievalBundle:
    """Dense + FTS + metadata retrieval with retry ladder and category filtering."""
    cfg = settings or get_settings()
    core = get_core_settings()

    # Production-safe: refuse contaminated compact+MF arm; disable compact for this call.
    if cfg.retrieval_compact_concept_query_enabled:
        try:
            assert_phase_b_eval_arm_safe(cfg)
        except PhaseBEvalArmUnsafe as exc:
            logger.error("phase_b_eval_arm_unsafe: %s — disabling compact for this section", exc)
            cfg = cfg.model_copy(update={"retrieval_compact_concept_query_enabled": False})

    if classification is None:
        classification = await classify_section_policies(
            section,
            contract_type=contract_type,
            settings=cfg,
        )

    attempts_meta: list[dict[str, Any]] = []
    hits: list[RetrievalHit] = []
    winning_step: dict[str, Any] = {}
    filter_meta: dict[str, Any] = {}
    query_meta_acc: dict[str, Any] = {}
    max_attempts = max(1, cfg.retrieval_max_attempts)

    for attempt_index in range(max_attempts):
        query, categories, wants_category_filter, query_meta = _query_for_attempt(
            classification,
            section,
            attempt_index,
            contract_routing=contract_routing,
            settings=cfg,
            llm_retrieval_queries=llm_retrieval_queries,
        )
        if attempt_index == 0:
            query_meta_acc = dict(query_meta)
        use_category_filter = wants_category_filter and cfg.retrieval_category_hard_filter
        # B1b: only kill filter when meaning-first ON and keeps_category_filter is False.
        if (
            cfg.retrieval_meaning_first_enabled
            and not cfg.retrieval_meaning_first_keeps_category_filter
        ):
            use_category_filter = False
        if cfg.retrieval_skip_hard_filter_for_general and _is_general_only(
            classification.categories
        ):
            use_category_filter = False

        named_doc_ids: list[str] = []
        if (
            attempt_index == 0
            and cfg.named_policy_routing_enabled
            and policy_catalog
        ):
            keys = extract_named_policy_title_keys(section.text or "")
            named_doc_ids = resolve_named_policy_doc_ids(keys, policy_catalog)
            if named_doc_ids:
                filter_meta["named_policy_keys"] = keys
                filter_meta["named_policy_doc_ids"] = named_doc_ids

        filter_doc_ids, resolve_meta = await _resolve_filter_document_ids(
            client,
            tenant_id=tenant_id,
            categories=categories if use_category_filter else [],
            contract_type=contract_type,
            scope_document_ids=scope_document_ids,
            category_hard_filter=use_category_filter,
            cfg=cfg,
            policy_catalog=policy_catalog,
        )
        if attempt_index == 0:
            filter_meta = {**filter_meta, **resolve_meta}
        elif not filter_meta:
            filter_meta = resolve_meta

        if named_doc_ids and attempt_index == 0:
            scope_set = _parse_scope_ids(scope_document_ids)
            routed = [
                UUID(doc_id)
                for doc_id in named_doc_ids
                if not scope_set or doc_id in scope_set
            ]
            if routed:
                if filter_doc_ids is None:
                    filter_doc_ids = routed
                else:
                    filter_doc_ids = [doc_id for doc_id in filter_doc_ids if doc_id in routed] or routed
                filter_meta["named_policy_routing_applied"] = True

        if use_category_filter and filter_doc_ids is not None and not filter_doc_ids:
            step = {
                "attempt": attempt_index,
                "query": query,
                "category_hard_filter": True,
                "filter_document_count": 0,
                "dense_count": 0,
                "fts_count": 0,
                "metadata_count": 0,
                "union_count": 0,
                "final_count": 0,
            }
            step.update(
                {
                    k: v
                    for k, v in query_meta.items()
                    if k.startswith("query_")
                    or k.startswith("compact_")
                    or k.startswith("section_retrieval_")
                    or k.startswith("extract_llm_")
                }
            )
            attempts_meta.append(step)
            winning_step = step
            if resolve_meta.get("skipped_reason") == "no_indexed_playbook_for_categories":
                filter_meta["category_filter_miss"] = True
            continue

        fusion_weight, fusion_condition = _resolve_fusion_weight(
            cfg,
            core,
            query=query,
            section_title=section.title or section.section_id or "",
            named_policy_doc_ids=named_doc_ids
            or [str(x) for x in (filter_meta.get("named_policy_doc_ids") or [])],
            query_builder=str(query_meta.get("query_builder") or ""),
        )
        hits, step = await retrieve_hybrid_attempt(
            client,
            tenant_id=tenant_id,
            query=query,
            categories=categories,
            contract_type=contract_type,
            policy_type=policy_type,
            filter_doc_ids=filter_doc_ids,
            category_hard_filter=use_category_filter,
            attempt_index=attempt_index,
            cfg=cfg,
            core=core,
            fusion_retrieval_weight=fusion_weight,
        )
        step["fusion_condition"] = fusion_condition
        step.update(
            {
                k: v
                for k, v in query_meta.items()
                if k.startswith("query_")
                or k.startswith("compact_")
                or k.startswith("section_retrieval_")
                or k.startswith("extract_llm_")
            }
        )
        attempts_meta.append(step)
        winning_step = step
        if step["final_count"] > 0:
            break

    final_attempt = int(winning_step.get("attempt", 0) or 0)
    relevance_dropped = 0
    rejected_incompatible_family = 0
    if hits and cfg.retrieval_relevance_gate_enabled:
        catalog_cats = catalog_doc_categories(policy_catalog or [])
        if cfg.retrieval_coverage_filter_aligned:
            kw = relevance_filter_kwargs(cfg, stage="retrieval")
        else:
            kw = {
                "min_score": max(
                    cfg.retrieval_relevance_min_score,
                    cfg.compare_hit_min_relevance_score,
                ),
                "keep_best_fallback": cfg.retrieval_relevance_keep_best_fallback,
                "require_specific_overlap": False,
            }
        if cfg.retrieval_meaning_first_enabled and final_attempt >= 1:
            kw = {**kw, "require_specific_overlap": False}
        relevant, dropped = filter_hits_by_relevance(
            hits,
            section_categories=classification.categories,
            section_title=section.title or section.section_id,
            doc_catalog_categories=catalog_cats or None,
            **kw,
        )
        for hit in dropped:
            if is_incompatible_hit(
                classification.categories,
                section.title or section.section_id or "",
                hit,
                doc_catalog_categories=catalog_cats or None,
            ):
                rejected_incompatible_family += 1
        if relevant:
            relevance_dropped = len(dropped)
            hits = relevant

    paths: dict[str, Any] = {
        "categories": classification.categories,
        "query_terms": classification.query_terms,
        **filter_meta,
        **query_meta_acc,
        "attempts": attempts_meta,
        "final_attempt": final_attempt,
        "meaning_first_enabled": cfg.retrieval_meaning_first_enabled,
        "meaning_first_keeps_category_filter": (
            cfg.retrieval_meaning_first_keeps_category_filter
        ),
        "compact_concept_query_enabled": cfg.retrieval_compact_concept_query_enabled,
        "dynamic_fusion_enabled": cfg.retrieval_dynamic_fusion_enabled,
        "final_count": len(hits),
        "dense_count": winning_step.get("dense_count", 0),
        "fts_count": winning_step.get("fts_count", 0),
        "metadata_count": winning_step.get("metadata_count", 0),
        "union_count": winning_step.get("union_count", 0),
    }
    if filter_meta.get("category_filter_skipped") == "scope_fallback_on_category_miss":
        paths["category_filter_fallback_scope"] = True
        if len(hits) > 0:
            paths["category_filter_recovered_hit"] = True
        else:
            paths["category_filter_fallback_empty"] = True
    if rejected_incompatible_family:
        paths["rejected_incompatible_family"] = rejected_incompatible_family
    if winning_step.get("fusion_weight") is not None:
        paths["fusion_weight"] = winning_step.get("fusion_weight")
        paths["fusion_condition"] = winning_step.get("fusion_condition", "default")
    if hits and cfg.retrieval_relevance_gate_enabled and cfg.retrieval_coverage_filter_aligned:
        paths["relevance_gate_applied"] = True
        kw = relevance_filter_kwargs(cfg, stage="retrieval")
        paths["relevance_gate_overlap"] = kw["require_specific_overlap"]
    if relevance_dropped:
        paths["relevance_dropped"] = relevance_dropped
    if winning_step.get("reranker_used"):
        paths["reranker_used"] = winning_step["reranker_used"]
    if winning_step.get("reranker_backend"):
        paths["reranker_backend"] = winning_step["reranker_backend"]
    if classification.classify_warning:
        paths["classify_warning"] = classification.classify_warning

    return SectionRetrievalBundle(
        section_id=section.section_id,
        categories=classification.categories,
        policy_hits=hits,
        retrieval_meta=paths,
    )
