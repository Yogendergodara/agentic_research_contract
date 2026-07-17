"""Unified citation/ToA assembly pipeline for normal + deep delivery paths."""

from __future__ import annotations

import logging
import re
from typing import Any

from research_agent.citation_contaminants import (
    COURT_FEE_CONTAMINANTS,
    FINANCE_CRYPTO_BLOCKLIST,
    FOREIGN_MARKER_ALLOWLIST,
    STUCK_DOCUMENT_CONTAMINANTS,
)
from research_agent.citation_domain import (
    extract_citation_domain_keywords,
    filter_sources_by_citation_domain,
)
from research_agent.citation_guard import guard_citation_scope
from research_agent.context_audit import log_citation_retrieval
from research_agent.output_sanitizer import sanitize_output
from research_agent.report_sources import (
    cited_source_indices,
    ensure_sources_section,
    linkify_citations,
)
from research_agent.source_registry import (
    RetrievedSource,
    filter_citable_sources,
)

logger = logging.getLogger(__name__)

_LABEL_CITE_RE = re.compile(
    r"\[([A-Za-z][A-Za-z0-9 /&.\-]{0,40}):\s*(\d+)\]"
)


def scrub_domain_mismatched_prose(query: str, content: str) -> str:
    """Remove sticky contaminant phrases from body prose for the wrong domain."""
    if not content:
        return content
    keywords = {k.lower() for k in extract_citation_domain_keywords(query)}
    result = content
    for markers, allowed in FOREIGN_MARKER_ALLOWLIST:
        if keywords and not keywords.isdisjoint(allowed):
            continue
        # If no keywords extracted, still scrub Court-Fees / finance stickiness
        if not keywords and markers not in (
            COURT_FEE_CONTAMINANTS,
            FINANCE_CRYPTO_BLOCKLIST,
            STUCK_DOCUMENT_CONTAMINANTS,
        ):
            continue
        for marker in markers:
            if marker.lower() in (query or "").lower():
                continue
            if marker.lower() in result.lower():
                pattern = re.compile(re.escape(marker), re.IGNORECASE)
                result = pattern.sub(
                    "[citation removed — domain mismatch for this query]",
                    result,
                )
                logger.info("scrub_domain_mismatched_prose removed=%r", marker)
    return result


def reconcile_citation_indices(
    content: str,
    sources: list[RetrievedSource],
) -> str:
    """Drop or flag [Label:n] indices that exceed the filtered source pool."""
    if not content or not sources:
        # Strip orphaned citations when no eligible sources remain
        if not sources and content:
            return _LABEL_CITE_RE.sub("[citation removed — no matching turn source]", content)
        return content
    max_n = len(sources)

    def _repl(match: re.Match[str]) -> str:
        label, num_s = match.group(1), match.group(2)
        try:
            num = int(num_s)
        except ValueError:
            return match.group(0)
        if num < 1 or num > max_n:
            return f"[citation removed — {label}:{num} out of range]"
        return match.group(0)

    return _LABEL_CITE_RE.sub(_repl, content)


def assemble_citations(
    content: str,
    sources: list[Any],
    *,
    query: str,
    brief: str = "",
    retrieval_mode: int | None = None,
    conversation_id: str = "",
    skip_toa: bool = False,
) -> str:
    """Deterministic post-write citation assembly shared by normal and deep paths.

    Order:
      1. guard_citation_scope
      2. scrub_domain_mismatched_prose
      3. filter_sources_by_citation_domain
      4. reconcile [Label:n] indices
      5. holding scrub + grounding gate
      6. ensure_sources_section / linkify
      7. commencement annotate + numeric authority
      8. sanitize + audit log
    """
    text = content or ""
    if not text.strip():
        return text

    text = guard_citation_scope(brief, query, text)
    text = scrub_domain_mismatched_prose(query, text)

    typed: list[RetrievedSource] = []
    for item in sources or []:
        if isinstance(item, RetrievedSource):
            typed.append(item)
        elif isinstance(item, dict):
            try:
                typed.append(RetrievedSource(**item))
            except Exception:  # noqa: BLE001
                continue

    candidates = filter_citable_sources(typed)
    filtered = filter_sources_by_citation_domain(query, candidates)
    text = reconcile_citation_indices(text, filtered)

    try:
        from research_agent.holding_validation import scrub_known_holding_errors

        text = scrub_known_holding_errors(text)
    except Exception:  # noqa: BLE001
        pass

    try:
        from research_agent.validation.grounding import (
            apply_delivery_grounding_gate,
        )

        text, _issues = apply_delivery_grounding_gate(text, filtered)
    except Exception as exc:  # noqa: BLE001
        logger.debug("grounding gate skipped: %s", exc)

    if not skip_toa:
        text = ensure_sources_section(text, filtered, query=query)
        text = linkify_citations(text, filtered, query=query)

    try:
        from research_agent.validation.commencement import (
            annotate_commencement_status,
        )

        text = annotate_commencement_status(text, filtered)
    except Exception as exc:  # noqa: BLE001
        logger.debug("commencement annotate skipped: %s", exc)

    try:
        from research_agent.numeric_authority import (
            corpus_text_from_sources,
            enforce_numeric_authority,
        )

        corpus = corpus_text_from_sources(filtered)
        text, _ok = enforce_numeric_authority(text, corpus, query=query)
    except Exception as exc:  # noqa: BLE001
        logger.debug("numeric authority skipped: %s", exc)

    text = sanitize_output(text)

    try:
        body_cited = sorted(cited_source_indices(text))
        final_toa = [
            src
            for index, src in enumerate(filtered, 1)
            if index in body_cited
        ]
        log_citation_retrieval(
            query=query,
            conversation_id=conversation_id,
            citation_candidates=candidates,
            final_citations_used=final_toa,
            body_cited_indices=body_cited,
            extra={
                "stage": "assemble_citations",
                "domain_dropped_count": max(0, len(candidates) - len(filtered)),
                "retrieval_mode": retrieval_mode,
                "source_pool": "turn_filtered",
            },
        )
    except Exception as exc:  # noqa: BLE001
        logger.debug("citation audit skipped: %s", exc)

    return text
