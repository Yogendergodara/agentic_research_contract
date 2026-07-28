"""Evidence sufficiency gating for obligation compare (Phase R5 / PR-01)."""

from __future__ import annotations

import re

from document_core.schemas.chunk import RetrievalHit
from review_agent.config import ReviewSettings, get_settings
from review_agent.schemas.evidence_sufficiency import EvidenceSufficiencyResult
from review_agent.schemas.obligation import ContractObligation
from review_agent.schemas.obligation_retrieval import ObligationRetrievalBundle
from review_agent.schemas.routing_plan import CatalogMatchResult, ObligationRoutingPlan

from review_agent.services.concept_overlap import semantic_concept_overlap

_TOKEN_RE = re.compile(r"[a-z0-9]{3,}")


def _token_set(text: str) -> set[str]:
    return set(_TOKEN_RE.findall((text or "").lower()))


def concept_overlap_score(
    *,
    plan: ObligationRoutingPlan,
    obligation: ContractObligation,
    hits: list[RetrievalHit],
) -> float:
    left = _token_set(" ".join(plan.concepts))
    left |= _token_set(obligation.text or "")
    if not left or not hits:
        return 0.0
    best = 0.0
    for hit in hits:
        parent = hit.parent_chunk
        right = _token_set(f"{parent.title} {parent.text}")
        union = left | right
        if not union:
            continue
        best = max(best, len(left & right) / len(union))
    return round(best, 3)


def candidate_doc_coverage(
    hits: list[RetrievalHit],
    candidate_doc_ids: list[str],
) -> float:
    if not candidate_doc_ids:
        return 0.0
    covered = {
        str(hit.parent_chunk.document_id)
        for hit in hits
        if str(hit.parent_chunk.document_id) in candidate_doc_ids
    }
    return round(len(covered) / len(candidate_doc_ids), 3)


def _max_hit_score(hits: list[RetrievalHit]) -> float:
    if not hits:
        return 0.0
    return max(hit.score for hit in hits)


def _lexical_overlap_passes(concept_overlap: float, settings: ReviewSettings) -> bool:
    if settings.evidence_min_concept_overlap <= 0:
        return True
    return concept_overlap >= settings.evidence_min_concept_overlap


def _marginal_retrieval_defer_passes(
    *,
    max_score: float,
    concept_overlap: float,
    settings: ReviewSettings,
) -> bool:
    """Strong rerank + marginal lexical overlap — defer veto to compare LLM."""
    if max_score < settings.evidence_min_score:
        return False
    if settings.evidence_min_concept_overlap <= 0:
        return True
    return concept_overlap >= settings.evidence_min_concept_overlap * 0.5


def _rerank_bypass_passes(
    *,
    max_score: float,
    concept_overlap: float,
    routing_confidence: float,
    settings: ReviewSettings,
) -> bool:
    """PR-01 — cross-encoder score + marginal lexical overlap defers veto to compare LLM."""
    if not settings.evidence_rerank_bypass_enabled:
        return False
    if max_score < settings.evidence_min_score:
        return False
    if routing_confidence < settings.evidence_rerank_bypass_min_confidence:
        return False
    return _marginal_retrieval_defer_passes(
        max_score=max_score,
        concept_overlap=concept_overlap,
        settings=settings,
    )


def _semantic_overlap_passes(semantic_overlap: float | None, settings: ReviewSettings) -> bool:
    if not settings.evidence_semantic_overlap_enabled:
        return False
    if semantic_overlap is None:
        return False
    return semantic_overlap >= settings.evidence_min_semantic_overlap


def _hits_pass_gates(
    *,
    hit_count: int,
    max_score: float,
    concept_overlap: float,
    doc_coverage: float,
    routing_confidence: float,
    settings: ReviewSettings,
    semantic_overlap: float | None = None,
) -> bool:
    if hit_count < settings.evidence_min_hits:
        return False
    if max_score < settings.evidence_min_score:
        return False
    if settings.evidence_min_doc_coverage > 0 and doc_coverage < settings.evidence_min_doc_coverage:
        return False
    if _lexical_overlap_passes(concept_overlap, settings):
        return True
    if _semantic_overlap_passes(semantic_overlap, settings):
        return True
    return _rerank_bypass_passes(
        max_score=max_score,
        concept_overlap=concept_overlap,
        routing_confidence=routing_confidence,
        settings=settings,
    )


def _candidate_doc_ids(
    match: CatalogMatchResult,
    bundle: ObligationRetrievalBundle,
) -> list[str]:
    return list(bundle.candidate_doc_ids or match.candidate_doc_ids or [])


def _top_catalog_score(match: CatalogMatchResult) -> float:
    scores = match.candidate_scores or {}
    if not scores:
        return 0.0
    return max(float(v) for v in scores.values())


def _catalog_strong_defer_passes(
    *,
    match: CatalogMatchResult,
    hit_count: int,
    max_score: float,
    settings: ReviewSettings,
) -> bool:
    """PR-05B — fenced catalog match + retrieval hits defer overlap veto to compare LLM."""
    if not settings.evidence_catalog_strong_defer_enabled:
        return False
    if match.route_decision not in ("compare", "expand"):
        return False
    if not match.candidate_doc_ids:
        return False
    if _top_catalog_score(match) < settings.catalog_match_min_score:
        return False
    if hit_count < settings.evidence_min_hits:
        return False
    return max_score >= settings.evidence_min_score


def _marginal_score_defer_predicates(
    *,
    match: CatalogMatchResult,
    hit_count: int,
    max_score: float,
    settings: ReviewSettings,
) -> bool:
    """Shared bar: fenced candidates + hit_count + score ≥ min_score * exhausted ratio."""
    if not settings.evidence_expand_exhausted_defer_enabled:
        return False
    if match.route_decision not in ("compare", "expand") or not match.candidate_doc_ids:
        return False
    if hit_count < settings.evidence_min_hits:
        return False
    floor = settings.evidence_min_score * settings.evidence_expand_exhausted_min_score_ratio
    return max_score >= floor


def _expand_exhausted_marginal_defer_passes(
    *,
    match: CatalogMatchResult,
    hit_count: int,
    max_score: float,
    expand_round: int,
    settings: ReviewSettings,
) -> bool:
    """IPC6 — expand done + fenced candidates + marginal score → compare LLM."""
    if expand_round < settings.evidence_expand_max_rounds:
        return False
    return _marginal_score_defer_predicates(
        match=match,
        hit_count=hit_count,
        max_score=max_score,
        settings=settings,
    )


def _expand_early_defer_passes(
    *,
    match: CatalogMatchResult,
    hit_count: int,
    max_score: float,
    settings: ReviewSettings,
) -> bool:
    """Step2 E2 — same bar as exhausted-defer, before paying expand (kill-switched)."""
    if not settings.evidence_expand_early_defer_enabled:
        return False
    return _marginal_score_defer_predicates(
        match=match,
        hit_count=hit_count,
        max_score=max_score,
        settings=settings,
    )


def _expand_hopeless_skip_passes(
    *,
    match: CatalogMatchResult,
    bundle: ObligationRetrievalBundle,
    hit_count: int,
    max_score: float,
    settings: ReviewSettings,
) -> bool:
    """Step2 E3 — expand cannot recover: no hits and no fenced candidates (kill-switched).

    Does not skip when fenced candidates exist (retrieve may still land hits) or when
    early-defer bar already applies (handled separately).
    """
    if not settings.evidence_expand_skip_hopeless_enabled:
        return False
    candidates = _candidate_doc_ids(match, bundle)
    if candidates or match.candidate_doc_ids:
        return False
    if hit_count > 0:
        # Hits without fence and below defer floor — still allow expand unless farcical.
        floor = settings.evidence_min_score * settings.evidence_expand_exhausted_min_score_ratio
        return max_score < floor and not match.candidate_doc_ids
    return True


def _decision_instead_of_expand(
    *,
    match: CatalogMatchResult,
    bundle: ObligationRetrievalBundle,
    hit_count: int,
    max_score: float,
    settings: ReviewSettings,
) -> tuple[str, str] | None:
    """If expand should be short-circuited, return (decision, reason); else None."""
    if _expand_early_defer_passes(
        match=match,
        hit_count=hit_count,
        max_score=max_score,
        settings=settings,
    ):
        return ("compare", "expand_early_defer")
    if _expand_hopeless_skip_passes(
        match=match,
        bundle=bundle,
        hit_count=hit_count,
        max_score=max_score,
        settings=settings,
    ):
        return ("ipc", "expand_skip_hopeless")
    return None


def _low_routing_rerank_defer_passes(
    *,
    obligation: ContractObligation,
    plan: ObligationRoutingPlan,
    match: CatalogMatchResult,
    hit_count: int,
    max_score: float,
    concept_overlap: float,
    settings: ReviewSettings,
    semantic_overlap: float | None,
) -> bool:
    """IPC3 — strong retrieval defers low planner confidence to compare LLM."""
    if not settings.evidence_low_routing_rerank_defer_enabled:
        return False
    if plan.confidence >= settings.routing_ipc_max_confidence:
        return False
    candidates = list(match.candidate_doc_ids or [])
    if not candidates or match.route_decision not in ("compare", "expand"):
        return False
    if hit_count < settings.evidence_min_hits or max_score < settings.evidence_min_score:
        return False
    if _lexical_overlap_passes(concept_overlap, settings):
        return True
    if _semantic_overlap_passes(semantic_overlap, settings):
        return True
    if _catalog_strong_defer_passes(
        match=match,
        hit_count=hit_count,
        max_score=max_score,
        settings=settings,
    ):
        return True
    if _marginal_retrieval_defer_passes(
        max_score=max_score,
        concept_overlap=concept_overlap,
        settings=settings,
    ):
        return True
    return _rerank_bypass_passes(
        max_score=max_score,
        concept_overlap=concept_overlap,
        routing_confidence=plan.confidence,
        settings=settings,
    )


def _low_routing_strict_min_conf_defer_passes(
    *,
    plan: ObligationRoutingPlan,
    match: CatalogMatchResult,
    hit_count: int,
    max_score: float,
    concept_overlap: float,
    settings: ReviewSettings,
    hits: list[RetrievalHit] | None = None,
) -> bool:
    """R-LC1 — tight escape when planner conf is below min routing floor.

    Stricter than ``_low_routing_rerank_defer_passes``: requires *full* lexical
    overlap (not marginal), catalog top score at/above
    ``catalog_match_min_score * evidence_low_routing_strict_catalog_score_ratio``,
    and at least one retrieval hit from a fenced catalog candidate doc
    (wrong-family guard).
    """
    if plan.confidence >= settings.obligation_compare_min_routing_confidence:
        return False
    if match.route_decision not in ("compare", "expand"):
        return False
    candidates = [str(doc_id) for doc_id in (match.candidate_doc_ids or []) if str(doc_id)]
    if not candidates:
        return False
    if hit_count < settings.evidence_min_hits:
        return False
    if max_score < settings.evidence_min_score:
        return False
    if not _lexical_overlap_passes(concept_overlap, settings):
        return False
    ratio = float(settings.evidence_low_routing_strict_catalog_score_ratio)
    if ratio <= 0:
        return False
    floor = settings.catalog_match_min_score * ratio
    if _top_catalog_score(match) < floor:
        return False
    # Wrong-family guard: at least one hit must land in a fenced candidate doc.
    if hits is not None:
        allowed = set(candidates)
        if not any(str(hit.parent_chunk.document_id) in allowed for hit in hits):
            return False
    return True


def _should_defer_to_compare(
    *,
    match: CatalogMatchResult,
    hit_count: int,
    max_score: float,
    concept_overlap: float,
    plan: ObligationRoutingPlan,
    settings: ReviewSettings,
    semantic_overlap: float | None,
) -> bool:
    if _lexical_overlap_passes(concept_overlap, settings):
        return True
    if _semantic_overlap_passes(semantic_overlap, settings):
        return True
    if _catalog_strong_defer_passes(
        match=match,
        hit_count=hit_count,
        max_score=max_score,
        settings=settings,
    ):
        return True
    return _rerank_bypass_passes(
        max_score=max_score,
        concept_overlap=concept_overlap,
        routing_confidence=plan.confidence,
        settings=settings,
    )


def evaluate_evidence_sufficiency(
    *,
    obligation: ContractObligation,
    plan: ObligationRoutingPlan,
    match: CatalogMatchResult,
    bundle: ObligationRetrievalBundle,
    settings: ReviewSettings | None = None,
    expand_round: int = 0,
) -> EvidenceSufficiencyResult:
    cfg = settings or get_settings()
    hits = list(bundle.policy_hits)
    hit_count = len(hits)
    max_score = _max_hit_score(hits)
    overlap = concept_overlap_score(plan=plan, obligation=obligation, hits=hits)
    coverage = candidate_doc_coverage(hits, _candidate_doc_ids(match, bundle))
    semantic_overlap: float | None = None
    if cfg.evidence_semantic_overlap_enabled and hits:
        semantic_overlap = semantic_concept_overlap(
            obligation=obligation,
            plan=plan,
            hits=hits,
            settings=cfg,
        )

    catalog_strong = _catalog_strong_defer_passes(
        match=match,
        hit_count=hit_count,
        max_score=max_score,
        settings=cfg,
    )
    rerank_defer = _low_routing_rerank_defer_passes(
        obligation=obligation,
        plan=plan,
        match=match,
        hit_count=hit_count,
        max_score=max_score,
        concept_overlap=overlap,
        settings=cfg,
        semantic_overlap=semantic_overlap,
    )
    strict_defer = _low_routing_strict_min_conf_defer_passes(
        plan=plan,
        match=match,
        hit_count=hit_count,
        max_score=max_score,
        concept_overlap=overlap,
        settings=cfg,
        hits=hits,
    )
    catalog_top = round(_top_catalog_score(match), 4)

    base = EvidenceSufficiencyResult(
        obligation_id=obligation.obligation_id,
        hit_count=hit_count,
        max_relevance_score=round(max_score, 3),
        concept_overlap_score=overlap,
        candidate_doc_coverage=coverage,
        routing_confidence=plan.confidence,
        expand_round=expand_round,
        final_hits=hits,
        catalog_top_score=catalog_top,
        shadow_catalog_strong_defer=catalog_strong,
        shadow_low_routing_rerank_defer=rerank_defer,
        shadow_low_routing_strict_defer=strict_defer,
    )

    if bundle.skipped_reason:
        reason = bundle.skipped_reason
        if reason == "ipc_preflight":
            reason = "routing_or_skip"
        return base.model_copy(update={"decision": "ipc", "reason": reason})

    if cfg.evidence_compare_on_catalog_candidates:
        if match.route_decision == "ipc" and not match.candidate_doc_ids:
            return base.model_copy(
                update={"decision": "ipc", "reason": "routing_or_skip"},
            )
    elif match.route_decision == "ipc":
        return base.model_copy(
            update={"decision": "ipc", "reason": "routing_or_skip"},
        )

    gates_pass = _hits_pass_gates(
        hit_count=hit_count,
        max_score=max_score,
        concept_overlap=overlap,
        doc_coverage=coverage,
        routing_confidence=plan.confidence,
        settings=cfg,
        semantic_overlap=semantic_overlap,
    )
    if not gates_pass and catalog_strong:
        gates_pass = True

    if (
        plan.confidence < cfg.obligation_compare_min_routing_confidence
        and gates_pass
        and not catalog_strong
    ):
        gates_pass = False

    if plan.confidence < cfg.routing_ipc_max_confidence:
        if (
            plan.confidence < cfg.obligation_compare_min_routing_confidence
            and not catalog_strong
        ):
            # R-LC1 (opt-in, default OFF): strict defer only — full lexical + catalog floor.
            # Preserves intentional early IPC when flag is off (prod-safe default).
            if cfg.evidence_low_routing_min_conf_defer_enabled and strict_defer:
                return base.model_copy(
                    update={
                        "decision": "compare",
                        "reason": "low_routing_strict_defer",
                    },
                )
            return base.model_copy(
                update={"decision": "ipc", "reason": "low_routing_confidence"},
            )
        candidates = _candidate_doc_ids(match, bundle)
        if gates_pass:
            # Phase 3 RS-22: explicit return (was dead `pass` then fall-through to
            # the gates_pass compare return below). Same decision/reason.
            return base.model_copy(
                update={"decision": "compare", "reason": "evidence_sufficient"},
            )
        if _should_defer_to_compare(
            match=match,
            hit_count=hit_count,
            max_score=max_score,
            concept_overlap=overlap,
            plan=plan,
            settings=cfg,
            semantic_overlap=semantic_overlap,
        ):
            return base.model_copy(
                update={"decision": "compare", "reason": "evidence_sufficient"},
            )
        if (
            candidates
            and match.route_decision in ("expand", "compare")
            and expand_round < cfg.evidence_expand_max_rounds
        ):
            skip = _decision_instead_of_expand(
                match=match,
                bundle=bundle,
                hit_count=hit_count,
                max_score=max_score,
                settings=cfg,
            )
            if skip is not None:
                decision, reason = skip
                return base.model_copy(update={"decision": decision, "reason": reason})
            return base.model_copy(
                update={"decision": "expand", "reason": "insufficient_evidence"},
            )
        if rerank_defer:
            return base.model_copy(
                update={"decision": "compare", "reason": "evidence_sufficient"},
            )
        return base.model_copy(
            update={"decision": "ipc", "reason": "low_routing_confidence"},
        )

    if gates_pass:
        return base.model_copy(update={"decision": "compare", "reason": "evidence_sufficient"})

    if match.route_decision == "expand" and expand_round < cfg.evidence_expand_max_rounds:
        skip = _decision_instead_of_expand(
            match=match,
            bundle=bundle,
            hit_count=hit_count,
            max_score=max_score,
            settings=cfg,
        )
        if skip is not None:
            decision, reason = skip
            return base.model_copy(update={"decision": decision, "reason": reason})
        return base.model_copy(
            update={"decision": "expand", "reason": "insufficient_evidence"},
        )

    if _expand_exhausted_marginal_defer_passes(
        match=match,
        hit_count=hit_count,
        max_score=max_score,
        expand_round=expand_round,
        settings=cfg,
    ):
        return base.model_copy(
            update={"decision": "compare", "reason": "evidence_sufficient"},
        )

    reason = "insufficient_hits"
    if hit_count and max_score < cfg.evidence_min_score:
        if _expand_exhausted_marginal_defer_passes(
            match=match,
            hit_count=hit_count,
            max_score=max_score,
            expand_round=expand_round,
            settings=cfg,
        ):
            return base.model_copy(
                update={"decision": "compare", "reason": "evidence_sufficient"},
            )
        reason = "low_relevance_score"
    elif hit_count and not _lexical_overlap_passes(overlap, cfg):
        if _should_defer_to_compare(
            match=match,
            hit_count=hit_count,
            max_score=max_score,
            concept_overlap=overlap,
            plan=plan,
            settings=cfg,
            semantic_overlap=semantic_overlap,
        ):
            return base.model_copy(
                update={"decision": "compare", "reason": "evidence_sufficient"},
            )
        reason = "low_concept_overlap"
    elif _expand_exhausted_marginal_defer_passes(
        match=match,
        hit_count=hit_count,
        max_score=max_score,
        expand_round=expand_round,
        settings=cfg,
    ):
        return base.model_copy(
            update={"decision": "compare", "reason": "evidence_sufficient"},
        )
    return base.model_copy(update={"decision": "ipc", "reason": reason})


def tally_skip_reasons(
    results: dict[str, EvidenceSufficiencyResult],
) -> dict[str, int]:
    """Count evidence decisions by reason for pipeline diagnostics (P0)."""
    counts: dict[str, int] = {}
    for result in results.values():
        key = (result.reason or result.decision or "unknown").strip() or "unknown"
        counts[key] = counts.get(key, 0) + 1
    return counts


def tally_low_routing_shadow(
    results: dict[str, EvidenceSufficiencyResult],
    *,
    min_routing_confidence: float,
) -> dict[str, int]:
    """R-LC0 — count shadow defer signals among low-routing-confidence decisions."""
    out = {
        "low_routing_ipc": 0,
        "shadow_catalog_strong_would": 0,
        "shadow_rerank_defer_would": 0,
        "shadow_strict_defer_would": 0,
        "strict_defer_applied": 0,
    }
    for result in results.values():
        if result.reason == "low_routing_strict_defer":
            out["strict_defer_applied"] += 1
        if result.reason != "low_routing_confidence":
            continue
        if float(result.routing_confidence) >= min_routing_confidence:
            continue
        out["low_routing_ipc"] += 1
        if result.shadow_catalog_strong_defer:
            out["shadow_catalog_strong_would"] += 1
        if result.shadow_low_routing_rerank_defer:
            out["shadow_rerank_defer_would"] += 1
        if result.shadow_low_routing_strict_defer:
            out["shadow_strict_defer_would"] += 1
    return out