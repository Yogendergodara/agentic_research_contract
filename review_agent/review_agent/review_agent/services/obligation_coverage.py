"""Phase C — obligation family/mention coverage for ladder exit (flag default OFF)."""

from __future__ import annotations

from document_core.schemas.chunk import IndexedChunk, RetrievalHit
from document_core.schemas.taxonomy import normalize_categories
from review_agent.config import ReviewSettings
from review_agent.schemas.obligation import ContractObligation
from review_agent.schemas.routing_plan import ObligationRoutingPlan
from review_agent.services.named_policy_routing import extract_named_policy_title_keys
from review_agent.services.obligation_relevance import obligation_relevance_categories
from review_agent.services.policy_coverage import catalog_doc_categories
from review_agent.services.retrieval_relevance import _specific_categories


def _hit_title_blob(hit: RetrievalHit) -> str:
    parent = hit.parent_chunk
    text = (parent.text or "")[:200]
    return f"{parent.title or ''} {parent.section_id or ''} {text}".lower()


def _hit_specific_categories(
    hit: RetrievalHit,
    doc_catalog_categories: dict[str, list[str]] | None,
) -> set[str]:
    raw = (hit.parent_chunk.metadata or {}).get("categories")
    cats: list[str] = []
    if isinstance(raw, list):
        cats.extend(str(c) for c in raw)
    if doc_catalog_categories:
        cats.extend(doc_catalog_categories.get(str(hit.parent_chunk.document_id), []) or [])
    return set(_specific_categories(normalize_categories(cats)))


def required_obligation_families(
    *,
    obligation: ContractObligation,
    plan: ObligationRoutingPlan,
    section: IndexedChunk | None,
    settings: ReviewSettings,
) -> set[str]:
    """Locked definition: specific cats from obligation_relevance_categories + substantive type."""
    cats, _src = obligation_relevance_categories(
        plan=plan,
        obligation=obligation,
        section=section,
        settings=settings,
    )
    required = {c for c in normalize_categories(cats) if c != "general"}
    otype = (obligation.obligation_type or "").strip().lower()
    if otype and otype not in ("general", "boilerplate"):
        required.update(c for c in normalize_categories([otype]) if c != "general")
    return required


def explicit_mentions_unmatched(
    *,
    obligation: ContractObligation,
    plan: ObligationRoutingPlan,
    hits: list[RetrievalHit],
) -> list[str]:
    """Return mention keys not matched in hit titles/text (reuse named-policy extractors)."""
    mentions = [
        str(m).strip().lower()
        for m in list(obligation.explicit_policy_mentions or [])
        + list(plan.explicit_policy_mentions or [])
        if str(m).strip()
    ]
    # Also treat named-policy phrases in obligation text as mentions.
    mentions.extend(extract_named_policy_title_keys(obligation.text or ""))
    if not mentions:
        return []
    blobs = [_hit_title_blob(hit) for hit in hits]
    unmatched: list[str] = []
    seen: set[str] = set()
    for mention in mentions:
        key = mention.casefold()
        if key in seen:
            continue
        seen.add(key)
        if not any(key in blob or mention in blob for blob in blobs):
            unmatched.append(mention)
    return unmatched


def covered_families(
    hits: list[RetrievalHit],
    required: set[str],
    *,
    policy_catalog: list[dict] | None = None,
) -> set[str]:
    if not required or not hits:
        return set()
    catalog_cats = catalog_doc_categories(policy_catalog or [])
    covered: set[str] = set()
    for hit in hits:
        covered |= _hit_specific_categories(hit, catalog_cats or None) & required
    return covered


def obligation_hits_coverage_ok(
    hits: list[RetrievalHit],
    *,
    obligation: ContractObligation,
    plan: ObligationRoutingPlan,
    section: IndexedChunk | None,
    settings: ReviewSettings,
    policy_catalog: list[dict] | None = None,
) -> bool:
    """True when mentions and required families are covered (C3)."""
    if explicit_mentions_unmatched(obligation=obligation, plan=plan, hits=hits):
        return False
    required = required_obligation_families(
        obligation=obligation,
        plan=plan,
        section=section,
        settings=settings,
    )
    if not required:
        return True
    return covered_families(hits, required, policy_catalog=policy_catalog) == required
