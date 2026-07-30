"""Embedding generation for document chunk indexing (optional dependency)."""

from __future__ import annotations

import logging
import os
import threading
from functools import lru_cache
from typing import Literal

from document_core.config import get_settings

logger = logging.getLogger(__name__)

InputType = Literal["query", "document"]

# M3 — process-global encode bound (sync path; used from asyncio.to_thread too).
_embed_sema_lock = threading.Lock()
_embed_sema: threading.Semaphore | None = None
_embed_sema_limit: int | None = None


def reset_embed_concurrency_limiter() -> None:
    """Reset embed semaphore (tests / settings reload)."""
    global _embed_sema, _embed_sema_limit  # noqa: PLW0603
    with _embed_sema_lock:
        _embed_sema = None
        _embed_sema_limit = None


def _embed_concurrency_limit() -> int:
    """Effective limit: >=1 bounded; <=0 means unlimited."""
    settings = get_settings()
    try:
        return int(settings.embedding_max_concurrency)
    except (TypeError, ValueError):
        return 2


def _get_embed_semaphore() -> threading.Semaphore | None:
    """Return a threading.Semaphore for limit>=1, or None when unlimited (limit<=0)."""
    global _embed_sema, _embed_sema_limit  # noqa: PLW0603
    limit = _embed_concurrency_limit()
    if limit <= 0:
        return None
    limit = max(1, limit)
    with _embed_sema_lock:
        if _embed_sema is None or _embed_sema_limit != limit:
            _embed_sema = threading.Semaphore(limit)
            _embed_sema_limit = limit
            logger.info("embedding_max_concurrency=%s (threading.Semaphore)", limit)
        return _embed_sema


def _uses_search_prefixes(model_name: str) -> bool:
    lowered = model_name.lower()
    return "modernbert-embed" in lowered or "nomic-embed" in lowered


def _prefix_text(text: str, input_type: InputType) -> str:
    if input_type == "query":
        return f"search_query: {text}"
    return f"search_document: {text}"


def _prepare_texts(texts: list[str], input_type: InputType, model_name: str) -> list[str]:
    if not _uses_search_prefixes(model_name):
        return texts
    return [_prefix_text(text, input_type) for text in texts]


@lru_cache(maxsize=1)
def _load_model(model_name: str, truncate_dim: int | None):
    from sentence_transformers import SentenceTransformer

    kwargs: dict = {}
    if truncate_dim is not None:
        kwargs["truncate_dim"] = truncate_dim
    logger.info("loading embedding model: %s truncate_dim=%s", model_name, truncate_dim)
    return SentenceTransformer(model_name, **kwargs)


def embeddings_available() -> bool:
    settings = get_settings()
    if not settings.embedding_enabled:
        return False
    backend = (settings.embedding_backend or "local").lower()
    if backend in ("openai", "tei"):
        return bool(settings.embedding_base_url)
    try:
        import sentence_transformers  # noqa: F401
    except ImportError:
        return False
    return True


def _embed_api_key(settings) -> str:
    return (
        settings.embedding_api_key
        or os.environ.get("EMBEDDING_API_KEY")
        or os.environ.get("LLM_API_KEY")
        or ""
    )


def _embed_texts_unlocked(
    texts: list[str],
    *,
    input_type: InputType = "document",
) -> list[list[float]] | None:
    """Encode without acquiring the concurrency semaphore (caller holds it if needed)."""
    if not texts:
        return []
    settings = get_settings()
    if not settings.embedding_enabled:
        return None
    backend = (settings.embedding_backend or "local").lower()
    prepared = _prepare_texts(texts, input_type, settings.embedding_model)
    if backend == "openai":
        from document_core.embeddings.remote import embed_texts_openai

        if not settings.embedding_base_url:
            logger.warning("embedding_backend=openai but embedding_base_url is unset")
            return None
        return embed_texts_openai(
            prepared,
            base_url=settings.embedding_base_url,
            api_key=_embed_api_key(settings),
            model=settings.embedding_model,
            timeout_seconds=settings.embedding_timeout_seconds,
        )
    if backend == "tei":
        from document_core.embeddings.remote import embed_texts_tei

        if not settings.embedding_base_url:
            logger.warning("embedding_backend=tei but embedding_base_url is unset")
            return None
        return embed_texts_tei(
            prepared,
            base_url=settings.embedding_base_url,
            api_key=_embed_api_key(settings),
            timeout_seconds=settings.embedding_timeout_seconds,
        )
    try:
        truncate_dim = settings.embedding_truncate_dim or None
        model = _load_model(settings.embedding_model, truncate_dim)
        vectors = model.encode(prepared, normalize_embeddings=True)
        return [vector.tolist() for vector in vectors]
    except Exception as exc:  # noqa: BLE001
        logger.warning("embedding failed: %s", exc)
        return None


def embed_texts(
    texts: list[str],
    *,
    input_type: InputType = "document",
) -> list[list[float]] | None:
    """Return normalized embedding vectors or None if embeddings unavailable.

    M3: concurrent calls are bounded by ``embedding_max_concurrency`` via a
    ``threading.Semaphore`` (not asyncio — this runs in worker threads).
    """
    if not texts:
        return []
    settings = get_settings()
    if not settings.embedding_enabled:
        return None

    sem = _get_embed_semaphore()
    if sem is None:
        return _embed_texts_unlocked(texts, input_type=input_type)

    sem.acquire()
    try:
        return _embed_texts_unlocked(texts, input_type=input_type)
    finally:
        sem.release()


def embed_query(text: str) -> list[float] | None:
    batch = embed_texts([text], input_type="query")
    if batch is None:
        return None
    return batch[0]


def warm_embeddings() -> dict[str, object]:
    """Load the embedding model and run a tiny encode (sync, for startup warm).

    Safe to call repeatedly — ``_load_model`` is cached. Returns a small status
    dict for logging; never raises for "unavailable" (returns warmed=False).
    """
    import time

    started = time.perf_counter()
    if not embeddings_available():
        return {
            "warmed": False,
            "skipped": True,
            "reason": "embeddings_unavailable",
            "latency_ms": 0,
        }
    settings = get_settings()
    truncate_dim = settings.embedding_truncate_dim or None
    try:
        backend = (settings.embedding_backend or "local").lower()
        if backend == "local":
            _load_model(settings.embedding_model, truncate_dim)
        vector = embed_query("warmup")
    except Exception as exc:  # noqa: BLE001
        latency_ms = int((time.perf_counter() - started) * 1000)
        logger.warning("embedding warmup failed: %s", exc)
        return {
            "warmed": False,
            "skipped": False,
            "reason": f"error:{type(exc).__name__}",
            "latency_ms": latency_ms,
        }
    latency_ms = int((time.perf_counter() - started) * 1000)
    if not vector:
        return {
            "warmed": False,
            "skipped": False,
            "reason": "embed_query_empty",
            "latency_ms": latency_ms,
        }
    return {
        "warmed": True,
        "skipped": False,
        "reason": "ok",
        "latency_ms": latency_ms,
        "dim": len(vector),
    }


async def run_bounded_embed_warmup(
    *,
    enabled: bool = True,
    timeout_seconds: float = 45.0,
) -> dict[str, object]:
    """Run ``warm_embeddings`` in a thread with a hard timeout (MCP lifespan).

    On timeout/failure returns warmed=False so the server can still serve.
    Note: a timed-out worker thread may continue loading in the background;
    that is acceptable vs blocking readiness forever.
    """
    import asyncio

    if not enabled:
        return {
            "warmed": False,
            "skipped": True,
            "reason": "warmup_disabled",
            "latency_ms": 0,
        }
    if not embeddings_available():
        return {
            "warmed": False,
            "skipped": True,
            "reason": "embeddings_unavailable",
            "latency_ms": 0,
        }
    timeout = max(1.0, float(timeout_seconds))
    try:
        result = await asyncio.wait_for(
            asyncio.to_thread(warm_embeddings),
            timeout=timeout,
        )
        return dict(result) if isinstance(result, dict) else {
            "warmed": False,
            "skipped": False,
            "reason": "invalid_result",
            "latency_ms": 0,
        }
    except TimeoutError:
        logger.warning(
            "embedding warmup timed out after %.1fs — continuing without warm cache",
            timeout,
        )
        return {
            "warmed": False,
            "skipped": False,
            "reason": "timeout",
            "latency_ms": int(timeout * 1000),
        }
    except Exception as exc:  # noqa: BLE001
        logger.warning("embedding warmup failed: %s", exc)
        return {
            "warmed": False,
            "skipped": False,
            "reason": f"error:{type(exc).__name__}",
            "latency_ms": 0,
        }


def embed_documents(texts: list[str]) -> list[list[float]] | None:
    return embed_texts(texts, input_type="document")


def embed_text(text: str) -> list[float] | None:
    batch = embed_documents([text])
    if batch is None:
        return None
    return batch[0]
