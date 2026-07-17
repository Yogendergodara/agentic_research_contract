"""Curated knowledge base of famous Indian legal entities."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

_DEFAULT_KB_PATH = Path(__file__).resolve().parent / "data" / "famous_entities.json"


@dataclass
class LandmarkProceeding:
    title: str
    keywords: list[str] = field(default_factory=list)
    significance: int = 100


@dataclass
class KBEntity:
    id: str
    canonical_name: str
    aliases: list[str]
    entity_type: str
    landmark_proceedings: list[LandmarkProceeding] = field(default_factory=list)
    expanded_search_terms: list[str] = field(default_factory=list)
    temporal_hint: str | None = None
    domain: str = "criminal"

    @property
    def landmark_candidates(self) -> list[str]:
        return [lp.title for lp in self.landmark_proceedings] + [
            kw for lp in self.landmark_proceedings for kw in lp.keywords
        ]


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").lower().strip())


class EntityKnowledgeBase:
    """In-memory index over curated famous entities."""

    def __init__(self, path: Path | None = None) -> None:
        self._path = path or _DEFAULT_KB_PATH
        self._entities: list[KBEntity] = []
        self._alias_index: dict[str, KBEntity] = {}
        self._load()

    def _load(self) -> None:
        if not self._path.is_file():
            return
        raw = json.loads(self._path.read_text(encoding="utf-8"))
        for item in raw.get("entities", []):
            entity = KBEntity(
                id=item["id"],
                canonical_name=item["canonical_name"],
                aliases=list(item.get("aliases") or []),
                entity_type=item.get("entity_type", "unknown"),
                landmark_proceedings=[
                    LandmarkProceeding(
                        title=lp["title"],
                        keywords=list(lp.get("keywords") or []),
                        significance=int(lp.get("significance", 100)),
                    )
                    for lp in item.get("landmark_proceedings") or []
                ],
                expanded_search_terms=list(item.get("expanded_search_terms") or []),
                temporal_hint=item.get("temporal_hint"),
                domain=item.get("domain", "criminal"),
            )
            self._entities.append(entity)
            for term in [entity.canonical_name, *entity.aliases]:
                key = _normalize(term)
                if key and key not in self._alias_index:
                    self._alias_index[key] = entity

    def lookup(self, query: str) -> tuple[KBEntity | None, float]:
        """Return best KB match and confidence (0-100)."""
        if not query or not self._entities:
            return None, 0.0

        q_norm = _normalize(query)
        if not q_norm:
            return None, 0.0

        # Exact alias match
        if q_norm in self._alias_index:
            return self._alias_index[q_norm], 98.0

        # Substring match — query contains alias or alias contains query token
        best: KBEntity | None = None
        best_score = 0.0
        q_tokens = set(q_norm.split())

        for entity in self._entities:
            candidates = [_normalize(entity.canonical_name), *(_normalize(a) for a in entity.aliases)]
            for cand in candidates:
                if not cand:
                    continue
                if cand in q_norm or q_norm in cand:
                    score = 95.0 if len(cand) >= 4 else 85.0
                    if score > best_score:
                        best, best_score = entity, score
                else:
                    cand_tokens = set(cand.split())
                    overlap = q_tokens & cand_tokens
                    if overlap and len(overlap) >= max(1, len(cand_tokens) // 2):
                        score = 80.0 + min(10, len(overlap) * 3)
                        if score > best_score:
                            best, best_score = entity, score

        return best, best_score

    def all_entities(self) -> list[KBEntity]:
        return list(self._entities)

    def to_dict(self, entity: KBEntity) -> dict[str, Any]:
        return {
            "id": entity.id,
            "canonical_name": entity.canonical_name,
            "aliases": entity.aliases,
            "entity_type": entity.entity_type,
            "landmark_candidates": entity.landmark_candidates,
            "expanded_search_terms": entity.expanded_search_terms,
            "temporal_hint": entity.temporal_hint,
            "domain": entity.domain,
        }


_kb_singleton: EntityKnowledgeBase | None = None


def get_knowledge_base(path: Path | None = None) -> EntityKnowledgeBase:
    global _kb_singleton  # noqa: PLW0603
    if _kb_singleton is None or path is not None:
        _kb_singleton = EntityKnowledgeBase(path)
    return _kb_singleton
