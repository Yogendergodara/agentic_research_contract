"""Load tenant policy catalog entries from registry (Phase R2/R3)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from review_agent.clients.document_client import DocumentMCPClient


@dataclass(frozen=True)
class CatalogEntry:
    document_id: str
    policy_ref: str
    title: str
    aliases: list[str]
    topics: list[str]
    summary: str


def build_catalog_entry(record: Any) -> CatalogEntry:
    meta = dict(record.metadata or {})
    profile = meta.get("catalog_profile")
    if not isinstance(profile, dict):
        profile = {}
    # Fallback: title_aliases on registry metadata (pre-merge indexes / manifests).
    from document_core.services.catalog_alias_merge import (
        merge_title_aliases_into_catalog_profile,
        normalize_alias_list,
    )

    profile = merge_title_aliases_into_catalog_profile(profile, meta.get("title_aliases")) or {}
    title = str(record.title or "").strip()
    aliases = normalize_alias_list([*(profile.get("aliases") or [])])
    if title and title.lower() not in {a.lower() for a in aliases}:
        aliases = [title, *aliases]
    topics = [str(t).strip().lower() for t in (profile.get("topics") or []) if str(t).strip()]
    summary = str(profile.get("summary") or title).strip()
    return CatalogEntry(
        document_id=str(record.document_id),
        policy_ref=str(record.policy_ref or "").strip(),
        title=title,
        aliases=aliases,
        topics=topics,
        summary=summary,
    )


async def load_catalog_entries(
    client: DocumentMCPClient,
    tenant_id: str,
    *,
    use_cache: bool = True,
    index_generation: int | None = None,
) -> list[CatalogEntry]:
    if use_cache:
        from review_agent.config import get_settings
        from review_agent.services.routing_cache import get_catalog_snapshot

        settings = get_settings()
        if settings.routing_cache_enabled:
            from review_agent.services.review_index_pin import pinned_index_generation

            preferred = (
                index_generation
                if index_generation is not None
                else pinned_index_generation()
            )
            snapshot = await get_catalog_snapshot(
                client,
                tenant_id,
                settings=settings,
                index_generation=preferred,
            )
            return list(snapshot.entries)

    response = await client.list_policy_registry(
        tenant_id,
        kind="policy",
        index_status="indexed",
        expected_index_generation=index_generation,
    )
    return [build_catalog_entry(record) for record in response.policies]


def indexed_doc_id_set(entries: list[CatalogEntry]) -> set[str]:
    return {entry.document_id for entry in entries}
