"""Pluggable memory retrieval backend (the seam for pgvector / Qdrant).

The agents and graph never talk to a storage engine directly -- they go through
``get_memory_backend()``. Today the default is a fast, dependency-free
file/keyword backend. Swapping in semantic vector search later (pgvector or
Qdrant) is a drop-in: implement the same ``MemoryBackend`` interface and select
it with the ``MEMORY_BACKEND`` environment variable -- no changes to nodes,
tools, or prompts.

    # .env
    MEMORY_BACKEND=file        # default (keyword search over .md + transcripts)
    # MEMORY_BACKEND=pgvector  # semantic search in Postgres + pgvector (future)
    # MEMORY_BACKEND=qdrant    # semantic search in Qdrant (future)

Why a seam instead of committing to a vector DB now: the file backend keeps the
project runnable with zero infra, while this interface guarantees we can adopt
pgvector/Qdrant for scale + semantic recall without rewrites.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import List, Protocol

from deep_research_from_scratch.memory_namespace import get_active_namespace
from deep_research_from_scratch.memory_tools import (
    RECENCY_HALF_LIFE_HOURS,
    RECENCY_WEIGHT,
    SIMILARITY_WEIGHT,
    RecencyWeightedMemoryIndex,
    _keyword_similarity,
    _parse_entry_timestamp,
    _recency_score,
    get_auto_mem_path,
    load_transcript,
)
from deep_research_from_scratch.memory_store import search_memory_files, split_query_terms
from deep_research_from_scratch.postgres_memory_reader import fetch_matter_turns

logger = logging.getLogger(__name__)


@dataclass
class MemoryHit:
    """A single retrieval result from a memory backend."""

    text: str
    source: str
    score: float = 0.0


class MemoryBackend(Protocol):
    """Retrieval interface shared by every backend (file, pgvector, qdrant)."""

    def search_longterm(self, query: str, k: int = 5) -> List[MemoryHit]:
        """Recall durable cross-session facts relevant to ``query``."""
        ...

    def search_session(self, session_id: str, query: str, k: int = 5) -> List[MemoryHit]:
        """Recall older turns within a session relevant to ``query``."""
        ...

    def search_matter(
        self,
        tenant_id: str,
        matter_id: str | None,
        query: str,
        *,
        exclude_session_id: str | None = None,
        max_results: int = 10,
    ) -> List[MemoryHit]:
        """Recall turns from other sessions on the same matter."""
        ...


def _keyword_score(haystack: str, terms: List[str]) -> int:
    """Cheap relevance score: number of query terms present in the text."""
    low = haystack.lower()
    return sum(1 for t in terms if t in low)


class FileMemoryBackend:
    """Default backend: keyword search over MEMORY.md files and JSONL transcripts.

    Fast and dependency-free. Good enough until memory volume or paraphrase
    recall justifies a vector store, at which point ``PgVectorMemoryBackend`` /
    ``QdrantMemoryBackend`` implement this same interface.
    """

    def _terms(self, query: str) -> List[str]:
        return split_query_terms(query)

    def search_longterm(self, query: str, k: int = 5) -> List[MemoryHit]:
        terms = self._terms(query)
        hits: List[MemoryHit] = []
        auto_dir = get_auto_mem_path(get_active_namespace())
        for name, text in search_memory_files(auto_dir, query):
            score = _keyword_score(text, terms) if terms else 1
            if score > 0:
                hits.append(MemoryHit(text=text, source=name, score=float(score)))
        hits.sort(key=lambda h: h.score, reverse=True)
        return hits[:k]

    def search_session(self, session_id: str, query: str, k: int = 5) -> List[MemoryHit]:
        terms = self._terms(query)
        if not terms:
            return []

        transcript = load_transcript(session_id)
        # Exclude the verbatim recent window — those turns are already injected.
        # For short sessions (<= window size), search the full transcript.
        exclude_recent = 7
        if len(transcript) > exclude_recent:
            searchable = transcript[:-exclude_recent]
        else:
            searchable = list(transcript)
        if not searchable:
            return []

        now = datetime.now(timezone.utc)
        hits: List[MemoryHit] = []
        for i, entry in enumerate(searchable):
            msg = entry.get("message", {})
            text = msg.get("content", "")
            if not isinstance(text, str) or not text.strip():
                continue
            similarity = _keyword_similarity(text.strip(), terms)
            if similarity <= 0:
                continue
            recency = _recency_score(
                _parse_entry_timestamp(entry), now, RECENCY_HALF_LIFE_HOURS
            )
            combined = (SIMILARITY_WEIGHT * similarity) + (RECENCY_WEIGHT * recency)
            role = msg.get("role", entry.get("type", "unknown"))
            hits.append(
                MemoryHit(
                    text=f"[{role}] {text.strip()}",
                    source=f"{session_id}:turn{i}",
                    score=combined,
                )
            )
        hits.sort(key=lambda h: h.score, reverse=True)
        return hits[:k]

    def search_matter(
        self,
        tenant_id: str,
        matter_id: str | None,
        query: str,
        *,
        exclude_session_id: str | None = None,
        max_results: int = 10,
    ) -> List[MemoryHit]:
        """Recency-weighted recall across sessions tied to matter_id."""
        if not matter_id:
            logger.debug("matter_scoped_recall_skipped reason=no_matter_id")
            return []
        if not (os.environ.get("DATABASE_URL") or "").strip():
            return []

        rows = fetch_matter_turns(
            tenant_id or "default",
            matter_id,
            exclude_session_id=exclude_session_id,
            limit=200,
        )
        if exclude_session_id:
            rows = [r for r in rows if r.get("thread_id") != exclude_session_id]
        if not rows:
            return []

        now = datetime.now(timezone.utc)
        index = RecencyWeightedMemoryIndex()
        for i, row in enumerate(rows):
            created = row["created_at"]
            entry = {
                "timestamp": created.isoformat()
                if isinstance(created, datetime)
                else str(created),
                "message": {
                    "role": row.get("agent") or row.get("role", "unknown"),
                    "content": row.get("content", ""),
                },
            }
            index.add_entry(i, entry)

        results = index.retrieve_with_recency(query, current_timestamp=now, k=max_results)
        hits: List[MemoryHit] = []
        for result in results:
            row = rows[result.turn_number]
            ts = row["created_at"]
            date_str = ts.strftime("%Y-%m-%d") if isinstance(ts, datetime) else str(ts)[:10]
            role = row.get("agent") or row.get("role", "unknown")
            thread = row.get("thread_id", "session")
            text = f"On {date_str}, session {thread}, [{role}] discussed: {result.text}"
            hits.append(
                MemoryHit(
                    text=text,
                    source=f"matter:{matter_id}:{thread}:{result.turn_number}",
                    score=result.combined_score,
                )
            )
        if hits:
            logger.info(
                "matter_scoped_recall_used matter_id=%s turns_found=%d",
                matter_id,
                len(hits),
            )
        return hits


_BACKEND_SINGLETON: MemoryBackend | None = None


def get_memory_backend() -> MemoryBackend:
    """Return the configured memory backend (singleton).

    Selected via ``MEMORY_BACKEND`` (default ``"file"``). ``pgvector`` and
    ``qdrant`` are reserved for the semantic upgrade and raise a clear error
    until implemented, so the drop-in point is explicit.
    """
    global _BACKEND_SINGLETON
    if _BACKEND_SINGLETON is not None:
        return _BACKEND_SINGLETON

    choice = (os.environ.get("MEMORY_BACKEND") or "file").strip().lower()
    if choice == "file":
        _BACKEND_SINGLETON = FileMemoryBackend()
    elif choice in ("pgvector", "qdrant"):
        raise NotImplementedError(
            f"MEMORY_BACKEND='{choice}' is not implemented yet. Implement a "
            f"backend exposing search_longterm()/search_session() (use "
            f"model_config.get_embeddings() for vectors) and register it here."
        )
    else:
        raise ValueError(f"Unknown MEMORY_BACKEND='{choice}'. Use 'file', 'pgvector', or 'qdrant'.")

    return _BACKEND_SINGLETON


def format_hits(hits: List[MemoryHit], empty: str = "No relevant memories found.") -> str:
    """Render hits as a readable block for prompt injection."""
    if not hits:
        return empty
    return "\n\n".join(f"--- {h.source} ---\n{h.text}" for h in hits)
