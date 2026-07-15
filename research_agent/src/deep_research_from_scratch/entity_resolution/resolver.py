"""Entity resolution: KB lookup → LLM fallback → retrieval verification."""

from __future__ import annotations

import asyncio
import json
import logging
import re
from pathlib import Path
from typing import Any

from langchain_core.messages import HumanMessage

from deep_research_from_scratch.config import config as app_config
from deep_research_from_scratch.entity_resolution.knowledge_base import (
    EntityKnowledgeBase,
    get_knowledge_base,
)
from deep_research_from_scratch.model_config import get_chat_model, invoke_with_retry
from deep_research_from_scratch.validation.models import ResolvedEntity

logger = logging.getLogger(__name__)

_LLM_RESOLUTION_PROMPT = """You are an Indian legal entity resolver. Given a user query, identify the primary legal entity (person, case, scam, event, or statute).

Return ONLY valid JSON:
{{
  "entity": "canonical full name",
  "aliases": ["alias1", "alias2"],
  "entity_type": "person|case|scam|event|statute|unknown",
  "confidence": 0-100,
  "expanded_search_terms": ["term1", "term2"],
  "landmark_candidates": ["major proceeding or judgment"],
  "temporal_hint": "YYYY-MM or null",
  "domain": "criminal|constitutional|corporate|data_protection|civil|statutory"
}}

Query: {query}
"""


def _extract_query_text(query: str, messages: list | None = None) -> str:
    if query and query.strip():
        return query.strip()
    if messages:
        for msg in reversed(messages):
            content = getattr(msg, "content", None)
            if isinstance(content, str) and content.strip():
                return content.strip()
    return ""


def _normalize_for_match(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").lower().strip())


def _hit_text_blob(hit: Any) -> str:
    """Extract searchable text from a retrieval hit (dict or domain model)."""
    if isinstance(hit, dict):
        title = hit.get("title", "")
        snippet = hit.get("text_snippet") or hit.get("content") or ""
    else:
        title = getattr(hit, "title", "") or ""
        snippet = (
            getattr(hit, "text_snippet", None)
            or getattr(hit, "content", None)
            or ""
        )
    return _normalize_for_match(f"{title} {snippet}")


def _llm_resolve(query: str) -> ResolvedEntity | None:
    try:
        model = get_chat_model("fast")
        response = invoke_with_retry(
            model,
            [HumanMessage(content=_LLM_RESOLUTION_PROMPT.format(query=query))],
        )
        raw = str(getattr(response, "content", "") or "").strip()
        # Strip markdown fences if present
        if raw.startswith("```"):
            raw = re.sub(r"^```(?:json)?\s*", "", raw)
            raw = re.sub(r"\s*```$", "", raw)
        data = json.loads(raw)
        return ResolvedEntity(
            entity=str(data.get("entity") or query),
            aliases=list(data.get("aliases") or []),
            entity_type=str(data.get("entity_type") or "unknown"),
            confidence=float(data.get("confidence") or 60),
            expanded_search_terms=list(data.get("expanded_search_terms") or [query]),
            landmark_candidates=list(data.get("landmark_candidates") or []),
            temporal_hint=data.get("temporal_hint"),
            domain=str(data.get("domain") or "criminal"),
            resolution_method="llm",
            verified=False,
        )
    except Exception as exc:
        logger.warning("LLM entity resolution failed: %s", exc)
        return None


def _kb_to_resolved(kb_entity, confidence: float) -> ResolvedEntity:
    return ResolvedEntity(
        entity=kb_entity.canonical_name,
        entity_id=kb_entity.id,
        aliases=list(kb_entity.aliases),
        entity_type=kb_entity.entity_type,
        confidence=confidence,
        expanded_search_terms=list(kb_entity.expanded_search_terms or [kb_entity.canonical_name]),
        landmark_candidates=kb_entity.landmark_candidates,
        temporal_hint=kb_entity.temporal_hint,
        domain=kb_entity.domain,
        resolution_method="knowledge_base",
        verified=False,
    )


async def _verify_via_retrieval(
    resolved: ResolvedEntity,
    retrieval_client: Any | None,
) -> ResolvedEntity:
    """Confirm entity via Indian Kanoon search hits."""
    if retrieval_client is None:
        return resolved

    verify_query = resolved.entity
    if resolved.expanded_search_terms:
        verify_query = resolved.expanded_search_terms[0]

    try:
        # Verification is a nice-to-have confidence signal on the critical path
        # before research starts — bound it so a slow retrieval fan-out (~20s)
        # cannot stall the whole scope phase.
        hits = await asyncio.wait_for(
            retrieval_client.search(
                query=verify_query,
                search_type="all",
                max_results=5,
            ),
            timeout=app_config.ENTITY_VERIFICATION_TIMEOUT_SECONDS,
        )
    except Exception as exc:
        logger.warning("Entity verification search failed: %s", exc)
        return resolved.model_copy(
            update={"verification_note": f"Retrieval verification unavailable: {exc}"}
        )

    entity_norm = _normalize_for_match(resolved.entity)
    alias_norms = {_normalize_for_match(a) for a in resolved.aliases}
    alias_norms.add(entity_norm)

    matched = False
    for hit in hits or []:
        blob = _hit_text_blob(hit)
        for term in alias_norms:
            if term and len(term) >= 4 and term in blob:
                matched = True
                break
        if matched:
            break

    confidence = resolved.confidence
    if matched:
        confidence = min(100.0, confidence + 5.0)
        verified = True
        note = "Retrieval confirmed entity in top search results."
    else:
        confidence = max(20.0, confidence - 15.0)
        verified = False
        note = "Retrieval did not confirm entity in top search results."

    return resolved.model_copy(
        update={
            "confidence": confidence,
            "verified": verified,
            "verification_note": note,
        }
    )


async def resolve_entity(
    query: str,
    *,
    messages: list | None = None,
    retrieval_client: Any | None = None,
    kb: EntityKnowledgeBase | None = None,
    skip_verification: bool = False,
    preloaded: dict | None = None,
) -> ResolvedEntity | None:
    """Resolve query to a structured entity bundle."""
    if not app_config.ENABLE_ENTITY_RESOLUTION:
        return None

    if preloaded:
        try:
            resolved = ResolvedEntity(**preloaded)
            if not skip_verification and not resolved.verified:
                return await _verify_via_retrieval(resolved, retrieval_client)
            return resolved
        except Exception:
            pass

    text = _extract_query_text(query, messages)
    if not text:
        return None

    knowledge = kb or get_knowledge_base(
        Path(app_config.ENTITY_KB_PATH) if app_config.ENTITY_KB_PATH else None
    )

    kb_match, kb_confidence = knowledge.lookup(text)
    if kb_match and kb_confidence >= 80:
        resolved = _kb_to_resolved(kb_match, kb_confidence)
    else:
        # _llm_resolve is synchronous (including its time.sleep 429 backoff);
        # run it in a thread so the event loop and SSE progress keep flowing.
        resolved = await asyncio.to_thread(_llm_resolve, text)
        if resolved is None:
            if kb_match:
                resolved = _kb_to_resolved(kb_match, kb_confidence)
            else:
                return ResolvedEntity(
                    entity=text[:200],
                    entity_type="unknown",
                    confidence=30.0,
                    expanded_search_terms=[text[:200]],
                    resolution_method="fallback",
                    verified=False,
                    verification_note="Entity could not be confidently resolved.",
                )

    if skip_verification:
        return resolved
    return await _verify_via_retrieval(resolved, retrieval_client)


def resolve_entity_sync(
    query: str,
    *,
    messages: list | None = None,
    retrieval_client: Any | None = None,
    skip_verification: bool = False,
    preloaded: dict | None = None,
) -> ResolvedEntity | None:
    """Sync wrapper for graph nodes."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None

    coro = resolve_entity(
        query,
        messages=messages,
        retrieval_client=retrieval_client,
        skip_verification=skip_verification,
        preloaded=preloaded,
    )

    if loop and loop.is_running():
        import concurrent.futures

        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            return pool.submit(asyncio.run, coro).result()
    return asyncio.run(coro)


def resolved_entity_from_config(configurable: dict | None) -> dict | None:
    """Extract pre-resolved entity from LangGraph configurable."""
    if not configurable:
        return None
    bundle = configurable.get("resolved_entity")
    return bundle if isinstance(bundle, dict) else None
