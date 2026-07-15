"""Stage-0 / Track-A context audit logging.

Logs exactly what context is about to drive generation so wrong-topic failures
can be attributed to retrieval vs history assembly vs memory injection.
"""

from __future__ import annotations

import json
import logging
from typing import Any

logger = logging.getLogger("context_audit")
citation_logger = logging.getLogger("citation_audit")


def log_context_before_generation(
    *,
    stage: str,
    query: str,
    conversation_id: str | None = None,
    retrieved_docs: list[Any] | None = None,
    conversation_history: list[Any] | None = None,
    full_prompt: str | None = None,
    extra: dict[str, Any] | None = None,
) -> None:
    """Emit a structured audit record for one generation/context-assembly stage."""
    docs = retrieved_docs or []
    history = conversation_history or []

    titles: list[str] = []
    for doc in docs[:20]:
        if isinstance(doc, dict):
            titles.append(str(doc.get("title") or doc.get("url") or doc.get("source") or "UNKNOWN")[:120])
        else:
            titles.append(str(getattr(doc, "title", None) or getattr(doc, "url", None) or "UNKNOWN")[:120])

    history_topics: list[str] = []
    for msg in history[-8:]:
        if isinstance(msg, dict):
            history_topics.append(str(msg.get("content", ""))[:80])
        else:
            history_topics.append(str(getattr(msg, "content", "") or "")[:80])

    payload: dict[str, Any] = {
        "stage": stage,
        "conversation_id": conversation_id or "",
        "current_query": (query or "")[:300],
        "num_retrieved_docs": len(docs),
        "retrieved_doc_titles": titles,
        "conversation_history_length": len(history),
        "conversation_history_topics": history_topics,
        "full_prompt_char_count": len(full_prompt or ""),
        "full_prompt_first_500_chars": (full_prompt or "")[:500],
        "full_prompt_first_800_chars": (full_prompt or "")[:800],
    }
    if extra:
        payload["extra"] = extra

    try:
        logger.info("CONTEXT_AUDIT %s", json.dumps(payload, default=str))
    except Exception:  # noqa: BLE001
        logger.info(
            "CONTEXT_AUDIT stage=%s query=%s docs=%d history=%d",
            stage,
            (query or "")[:80],
            len(docs),
            len(history),
        )


def _title_of(doc: Any) -> str:
    if isinstance(doc, dict):
        return str(doc.get("title") or doc.get("url") or "UNKNOWN")[:120]
    return str(getattr(doc, "title", None) or getattr(doc, "url", None) or "UNKNOWN")[:120]


def log_citation_retrieval(
    *,
    query: str,
    conversation_id: str | None = None,
    citation_candidates: list[Any] | None = None,
    final_citations_used: list[Any] | None = None,
    body_cited_indices: list[int] | None = None,
    extra: dict[str, Any] | None = None,
) -> None:
    """Log citation/ToA assembly separately from answer-text generation."""
    candidates = citation_candidates or []
    finals = final_citations_used or []
    payload: dict[str, Any] = {
        "conversation_id": conversation_id or "",
        "query": (query or "")[:300],
        "citation_candidate_titles": [_title_of(c) for c in candidates[:25]],
        "final_citation_titles": [_title_of(c) for c in finals[:25]],
        "body_cited_indices": list(body_cited_indices or []),
        "num_candidates": len(candidates),
        "num_final": len(finals),
    }
    if extra:
        payload["extra"] = extra
    try:
        citation_logger.info("CITATION_AUDIT %s", json.dumps(payload, default=str))
    except Exception:  # noqa: BLE001
        citation_logger.info(
            "CITATION_AUDIT query=%s candidates=%d final=%d",
            (query or "")[:80],
            len(candidates),
            len(finals),
        )
