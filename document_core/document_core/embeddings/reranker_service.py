"""Cross-encoder / TEI reranking for retrieval precision (optional dependency)."""

from __future__ import annotations

import logging
import os
from functools import lru_cache

from document_core.config import get_settings

logger = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def _load_cross_encoder(model_name: str):
    from sentence_transformers import CrossEncoder

    logger.info("loading reranker model: %s", model_name)
    return CrossEncoder(model_name)


def _local_available() -> bool:
    try:
        import sentence_transformers  # noqa: F401
    except ImportError:
        return False
    return True


def _rerank_api_key(settings) -> str:
    return (
        settings.reranker_api_key
        or os.environ.get("RERANKER_API_KEY")
        or os.environ.get("EMBEDDING_API_KEY")
        or os.environ.get("LLM_API_KEY")
        or ""
    )


def reranker_available() -> bool:
    settings = get_settings()
    if not settings.reranker_enabled:
        return False
    backend = (settings.reranker_backend or "cross_encoder").lower()
    if backend in ("tei", "http"):
        if settings.reranker_base_url:
            return True
        return bool(settings.reranker_fallback_local and _local_available())
    if backend == "lexical":
        return True
    return _local_available()


def _score_local(query: str, passages: list[str], model_name: str) -> list[float] | None:
    try:
        model = _load_cross_encoder(model_name)
        pairs = [(query, passage or "") for passage in passages]
        raw = model.predict(pairs)
        return [float(score) for score in raw]
    except Exception as exc:  # noqa: BLE001
        logger.warning("cross-encoder rerank failed: %s", exc)
        return None


def score_query_passages(
    query: str,
    passages: list[str],
) -> list[float] | None:
    """Return reranker scores aligned with passages, or None on failure."""
    if not passages:
        return []
    if not reranker_available():
        return None
    q = (query or "").strip()
    if not q:
        return None

    settings = get_settings()
    backend = (settings.reranker_backend or "cross_encoder").lower()
    max_chars = max(1, int(settings.reranker_max_passage_chars or 2000))
    clipped = [(p or "")[:max_chars] for p in passages]

    if backend in ("tei", "http") and settings.reranker_base_url:
        from document_core.embeddings.remote import rerank_texts_tei

        scores = rerank_texts_tei(
            q,
            clipped,
            base_url=settings.reranker_base_url,
            api_key=_rerank_api_key(settings),
            timeout_seconds=settings.reranker_timeout_seconds,
        )
        if scores is not None:
            return scores
        if settings.reranker_fallback_local and _local_available():
            logger.warning("tei/http rerank failed; falling back to local CrossEncoder")
            return _score_local(q, clipped, settings.reranker_model)
        return None

    if backend == "lexical":
        # Caller may fuse lexical elsewhere; treat as unavailable here.
        return None

    return _score_local(q, clipped, settings.reranker_model)
