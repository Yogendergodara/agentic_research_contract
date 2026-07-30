"""Remote embedding backends (OpenAI-compatible + HuggingFace TEI)."""

from __future__ import annotations

import logging
import math
from typing import Sequence

import httpx

logger = logging.getLogger(__name__)


def _normalize(vector: Sequence[float]) -> list[float] | None:
    if not vector or not all(math.isfinite(float(x)) for x in vector):
        return None
    sq_sum = sum(float(x) * float(x) for x in vector)
    if sq_sum < 1e-12:
        return None
    norm = math.sqrt(sq_sum)
    return [float(x) / norm for x in vector]


def _openai_embeddings_url(base_url: str) -> str:
    """Accept .../embed-base or .../embed-base/v1 → .../v1/embeddings."""
    base = base_url.rstrip("/")
    if base.endswith("/v1"):
        return f"{base}/embeddings"
    return f"{base}/v1/embeddings"


def embed_texts_openai(
    texts: list[str],
    *,
    base_url: str,
    api_key: str,
    model: str,
    timeout_seconds: float = 60.0,
) -> list[list[float]] | None:
    """POST OpenAI-compatible /v1/embeddings."""
    if not texts:
        return []
    url = _openai_embeddings_url(base_url)
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    try:
        with httpx.Client(timeout=timeout_seconds) as client:
            response = client.post(
                url,
                headers=headers,
                json={"input": texts, "model": model},
            )
            response.raise_for_status()
            payload = response.json()
        rows = payload.get("data") or []
        rows = sorted(rows, key=lambda row: int(row.get("index", 0)))
        vectors = [row.get("embedding") for row in rows]
        if len(vectors) != len(texts) or any(v is None for v in vectors):
            logger.warning("openai embed size mismatch texts=%s vectors=%s", len(texts), len(vectors))
            return None
        normalized = [_normalize(v) for v in vectors]
        if any(n is None for n in normalized):
            logger.warning("openai embed contains zero-norm or non-finite vector")
            return None
        return normalized  # type: ignore[return-value]
    except Exception as exc:  # noqa: BLE001
        logger.warning("openai embed failed: %s", exc)
        return None


def embed_texts_tei(
    texts: list[str],
    *,
    base_url: str,
    api_key: str,
    timeout_seconds: float = 60.0,
) -> list[list[float]] | None:
    """POST {base}/embed (HuggingFace Text Embeddings Inference)."""
    if not texts:
        return []
    base = base_url.rstrip("/")
    if base.endswith("/v1"):
        base = base[:-3]
    url = f"{base}/embed"
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    try:
        with httpx.Client(timeout=timeout_seconds) as client:
            response = client.post(url, headers=headers, json={"inputs": texts})
            response.raise_for_status()
            payload = response.json()
        if not isinstance(payload, list) or len(payload) != len(texts):
            logger.warning("tei embed size mismatch texts=%s", len(texts))
            return None
        normalized = [_normalize(row) for row in payload]
        if any(n is None for n in normalized):
            logger.warning("tei embed contains zero-norm or non-finite vector")
            return None
        return normalized  # type: ignore[return-value]
    except Exception as exc:  # noqa: BLE001
        logger.warning("tei embed failed: %s", exc)
        return None


def rerank_texts_tei(
    query: str,
    passages: list[str],
    *,
    base_url: str,
    api_key: str,
    timeout_seconds: float = 30.0,
) -> list[float] | None:
    """POST {base}/rerank (HuggingFace TEI reranker)."""
    if not passages:
        return []
    base = base_url.rstrip("/")
    if base.endswith("/v1"):
        base = base[:-3]
    url = f"{base}/rerank"
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    # TEI accepts texts= or documents= depending on version; try texts first.
    body = {"query": query, "texts": passages}
    try:
        with httpx.Client(timeout=timeout_seconds) as client:
            response = client.post(url, headers=headers, json=body)
            if response.status_code == 422:
                response = client.post(
                    url,
                    headers=headers,
                    json={"query": query, "documents": passages},
                )
            response.raise_for_status()
            payload = response.json()
        # TEI returns [{"index": i, "score": s}, ...] unordered by score.
        if isinstance(payload, list):
            scores = [0.0] * len(passages)
            for row in payload:
                idx = int(row.get("index", -1))
                if 0 <= idx < len(scores):
                    scores[idx] = float(row.get("score", 0.0))
            return scores
        logger.warning("tei rerank unexpected payload type=%s", type(payload).__name__)
        return None
    except Exception as exc:  # noqa: BLE001
        logger.warning("tei rerank failed: %s", exc)
        return None
