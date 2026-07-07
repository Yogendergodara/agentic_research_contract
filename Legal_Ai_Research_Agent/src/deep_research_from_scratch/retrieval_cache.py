"""TTL retrieval cache for statute, case, and query results.

In-memory cache with optional on-disk JSON persistence. Used by
``retrieval_bridge`` to avoid redundant MCP search/fetch calls.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import time
from pathlib import Path
from typing import Any

from deep_research_from_scratch.config import config as app_config

logger = logging.getLogger(__name__)

_CACHE: dict[str, tuple[float, Any]] = {}
_DISK_DIR: Path | None = None


def _disk_dir() -> Path:
    global _DISK_DIR  # noqa: PLW0603
    if _DISK_DIR is None:
        base = Path(__file__).resolve().parents[3] / ".retrieval_cache"
        base.mkdir(parents=True, exist_ok=True)
        _DISK_DIR = base
    return _DISK_DIR


def _ttl_for_category(category: str) -> int:
    mapping = {
        "statute": app_config.RETRIEVAL_CACHE_TTL_STATUTE,
        "case": app_config.RETRIEVAL_CACHE_TTL_CASE,
        "query": app_config.RETRIEVAL_CACHE_TTL_QUERY,
        "fetch": app_config.RETRIEVAL_CACHE_TTL_CASE,
    }
    return int(mapping.get(category, app_config.RETRIEVAL_CACHE_TTL_QUERY))


def _disk_path(key: str) -> Path:
    safe = hashlib.sha256(key.encode("utf-8")).hexdigest()
    return _disk_dir() / f"{safe}.json"


def normalize_query(query: str) -> str:
    """Normalize a search query for stable cache keys."""
    return re.sub(r"\s+", " ", (query or "").strip().lower())


def statute_key(statute_code: str, section: str) -> str:
    code = re.sub(r"[^a-z0-9]+", "-", (statute_code or "").lower()).strip("-")
    sec = re.sub(r"[^a-z0-9]+", "-", (section or "").lower()).strip("-")
    return f"statute:{code}:{sec}"


def case_key(case_name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", (case_name or "").lower()).strip("-")
    return f"case:{slug}"


def query_key(query: str) -> str:
    normalized = normalize_query(query)
    digest = hashlib.sha1(normalized.encode("utf-8")).hexdigest()[:16]
    return f"query:{digest}"


def fetch_key(url: str) -> str:
    normalized = (url or "").strip().lower()
    digest = hashlib.sha1(normalized.encode("utf-8")).hexdigest()[:16]
    return f"fetch:{digest}"


def get_cached(key: str, *, category: str = "query") -> Any | None:
    """Return cached value if present and not expired."""
    if not app_config.ENABLE_RETRIEVAL_CACHE:
        return None

    now = time.time()
    ttl = _ttl_for_category(category)

    entry = _CACHE.get(key)
    if entry is not None:
        expires_at, value = entry
        if now < expires_at:
            logger.debug("[cache] HIT memory %s", key)
            return value
        _CACHE.pop(key, None)

    path = _disk_path(key)
    if path.is_file():
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            if now < float(payload.get("expires_at", 0)):
                value = payload.get("value")
                _CACHE[key] = (float(payload["expires_at"]), value)
                logger.debug("[cache] HIT disk %s", key)
                return value
            path.unlink(missing_ok=True)
        except (OSError, json.JSONDecodeError, TypeError, ValueError):
            path.unlink(missing_ok=True)

    logger.debug("[cache] MISS %s", key)
    return None


def set_cached(key: str, value: Any, *, category: str = "query") -> None:
    """Store a value in memory and on disk."""
    if not app_config.ENABLE_RETRIEVAL_CACHE:
        return

    ttl = _ttl_for_category(category)
    expires_at = time.time() + ttl
    _CACHE[key] = (expires_at, value)

    path = _disk_path(key)
    try:
        path.write_text(
            json.dumps({"key": key, "expires_at": expires_at, "value": value}),
            encoding="utf-8",
        )
    except OSError as exc:
        logger.debug("[cache] disk write failed for %s: %s", key, exc)


def clear_cache() -> None:
    """Clear in-memory and on-disk cache entries (for tests)."""
    _CACHE.clear()
    base = Path(__file__).resolve().parents[3] / ".retrieval_cache"
    if base.exists():
        for path in base.glob("*.json"):
            path.unlink(missing_ok=True)
