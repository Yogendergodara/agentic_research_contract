"""R10 — canonicalize section bindings to authoritative indexed parents.

Hit-local (compare): uses retrieval hits only — no MCP list_sections.
Store-local (grounding): get_section / list_sections with tenant+doc cache.

Never invents quote text. Ambiguous matches do not remap.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from uuid import UUID

from document_core.schemas.chunk import (
    ChunkRole,
    GetSectionRequest,
    IndexedChunk,
    ListSectionsRequest,
    RetrievalHit,
)
from document_core.services.quote_match import quote_matches
from review_agent.clients.document_client import DocumentMCPClient

# DA4: short/generic quotes must not unique-match remap.
_MIN_UNIQUE_QUOTE_CHARS = 20


@dataclass(frozen=True)
class ResolveResult:
    """Outcome of attempting to fix a missing/wrong section_id."""

    ok: bool
    section_id: str
    reason: str
    """ok | unique_quote_match | sole_parent | ambiguous | none | exact | disabled"""
    prior_section_id: str = ""
    text: str = ""


@dataclass(frozen=True)
class PolicyDocBindResult:
    """Fail-closed bind of policy_document_id from quote∩hits."""

    ok: bool
    document_id: str = ""
    section_id: str = ""
    reason: str = "none"
    """unique_quote_match | ambiguous | none | short_quote"""


def min_resolve_quote_chars(configured_min: int = 12) -> int:
    return max(int(configured_min or 0), _MIN_UNIQUE_QUOTE_CHARS)


def unique_policy_doc_from_quote_hits(
    *,
    quote: str,
    hits: list[RetrievalHit],
    min_quote_chars: int = 12,
) -> PolicyDocBindResult:
    """Bind policy doc/section only when quote uniquely matches one parent.

    Fail-closed on 0 or ≥2 distinct (document_id, section_id) matches.
    Uses quote_matches (normalize); never invents quote text.
    """
    q = (quote or "").strip()
    min_chars = min_resolve_quote_chars(min_quote_chars)
    if len(q) < min_chars:
        return PolicyDocBindResult(ok=False, reason="short_quote")
    if not hits:
        return PolicyDocBindResult(ok=False, reason="none")

    matched: list[tuple[str, str, str]] = []
    seen: set[tuple[str, str]] = set()
    for hit in hits:
        parent = hit.parent_chunk
        if not _is_parent_chunk(parent):
            continue
        text = _parent_text(parent)
        if not text or not quote_matches(q, text):
            continue
        doc = str(parent.document_id).strip()
        sid = (parent.section_id or "").strip()
        if not doc or not sid:
            continue
        key = (doc, sid)
        if key in seen:
            continue
        seen.add(key)
        matched.append((doc, sid, text))

    if len(matched) == 1:
        doc, sid, _text = matched[0]
        return PolicyDocBindResult(
            ok=True,
            document_id=doc,
            section_id=sid,
            reason="unique_quote_match",
        )
    if len(matched) > 1:
        return PolicyDocBindResult(ok=False, reason="ambiguous")
    return PolicyDocBindResult(ok=False, reason="none")



def _parent_text(chunk: IndexedChunk | None) -> str:
    if chunk is None:
        return ""
    text = getattr(chunk, "text", None)
    if not isinstance(text, str):
        return ""
    return text.strip()


def _is_parent_chunk(chunk: IndexedChunk) -> bool:
    role = getattr(chunk, "chunk_role", None)
    if role is None:
        return True
    if role == ChunkRole.PARENT:
        return True
    return str(getattr(role, "value", role)) == "parent"


def resolve_section_from_hits(
    *,
    document_id: str,
    section_id: str,
    quote: str,
    hits: list[RetrievalHit],
    min_quote_chars: int = 12,
) -> ResolveResult:
    """Hit-local resolve (compare path). No MCP calls."""
    doc = (document_id or "").strip()
    sid = (section_id or "").strip()
    q = (quote or "").strip()
    prior = sid
    if not doc:
        return ResolveResult(ok=False, section_id=sid, reason="none", prior_section_id=prior)

    exact_text = ""
    parents: list[IndexedChunk] = []
    seen: set[str] = set()
    for hit in hits:
        parent = hit.parent_chunk
        if str(parent.document_id) != doc:
            continue
        if not _is_parent_chunk(parent):
            continue
        text = _parent_text(parent)
        if not text:
            continue
        psid = (parent.section_id or "").strip()
        if psid == sid and sid:
            exact_text = text
        if psid and psid not in seen:
            seen.add(psid)
            parents.append(parent)

    if exact_text:
        return ResolveResult(
            ok=True,
            section_id=sid,
            reason="exact",
            prior_section_id=prior,
            text=exact_text,
        )

    min_chars = min_resolve_quote_chars(min_quote_chars)
    if q and len(q) >= min_chars:
        matches = [p for p in parents if quote_matches(q, _parent_text(p))]
        if len(matches) == 1:
            chosen = matches[0]
            return ResolveResult(
                ok=True,
                section_id=(chosen.section_id or "").strip(),
                reason="unique_quote_match",
                prior_section_id=prior,
                text=_parent_text(chosen),
            )
        if len(matches) > 1:
            return ResolveResult(
                ok=False,
                section_id=sid,
                reason="ambiguous",
                prior_section_id=prior,
            )

    if len(parents) == 1:
        only = parents[0]
        text = _parent_text(only)
        if not q or quote_matches(q, text):
            return ResolveResult(
                ok=True,
                section_id=(only.section_id or "").strip(),
                reason="sole_parent",
                prior_section_id=prior,
                text=text,
            )

    return ResolveResult(ok=False, section_id=sid, reason="none", prior_section_id=prior)


async def resolve_section_from_store(
    client: DocumentMCPClient,
    *,
    tenant_id: str,
    document_id: UUID,
    section_id: str,
    quote: str,
    cache: dict[tuple[str, str], list[IndexedChunk]],
    min_quote_chars: int = 12,
) -> ResolveResult:
    """Store-local resolve (grounding path). Cache key = (tenant_id, document_id)."""
    tenant = (tenant_id or "").strip()
    sid = (section_id or "").strip()
    q = (quote or "").strip()
    prior = sid
    if not tenant:
        return ResolveResult(ok=False, section_id=sid, reason="none", prior_section_id=prior)

    exact = await client.get_section(
        GetSectionRequest(
            tenant_id=tenant,
            document_id=document_id,
            section_id=sid,
        )
    )
    exact_text = _parent_text(exact)
    if exact_text:
        return ResolveResult(
            ok=True,
            section_id=sid,
            reason="exact",
            prior_section_id=prior,
            text=exact_text,
        )

    cache_key = (tenant, str(document_id))
    if cache_key not in cache:
        sections = await client.list_sections(
            ListSectionsRequest(
                tenant_id=tenant,
                document_id=document_id,
            )
        )
        cache[cache_key] = [
            s
            for s in sections
            if _is_parent_chunk(s) and _parent_text(s)
        ]
    parents = cache[cache_key]

    min_chars = min_resolve_quote_chars(min_quote_chars)
    if q and len(q) >= min_chars:
        matches = [p for p in parents if quote_matches(q, _parent_text(p))]
        if len(matches) == 1:
            chosen = matches[0]
            return ResolveResult(
                ok=True,
                section_id=(chosen.section_id or "").strip(),
                reason="unique_quote_match",
                prior_section_id=prior,
                text=_parent_text(chosen),
            )
        if len(matches) > 1:
            return ResolveResult(
                ok=False,
                section_id=sid,
                reason="ambiguous",
                prior_section_id=prior,
            )

    if len(parents) == 1:
        only = parents[0]
        text = _parent_text(only)
        if not q or quote_matches(q, text):
            return ResolveResult(
                ok=True,
                section_id=(only.section_id or "").strip(),
                reason="sole_parent",
                prior_section_id=prior,
                text=text,
            )

    return ResolveResult(ok=False, section_id=sid, reason="none", prior_section_id=prior)


async def resolve_section_on_quote_fail(
    client: DocumentMCPClient,
    *,
    tenant_id: str,
    document_id: UUID,
    section_id: str,
    quote: str,
    cache: dict[tuple[str, str], list[IndexedChunk]],
    min_quote_chars: int = 12,
) -> ResolveResult:
    """After MCP fail: remap only when quote uniquely matches one other parent.

    Fail-closed on 0 or ≥2 matches. Does not treat current section as success
    unless the quote actually matches it (unlike resolve_section_from_store exact).
    """
    tenant = (tenant_id or "").strip()
    sid = (section_id or "").strip()
    q = (quote or "").strip()
    prior = sid
    if not tenant or not q:
        return ResolveResult(ok=False, section_id=sid, reason="none", prior_section_id=prior)

    min_chars = min_resolve_quote_chars(min_quote_chars)
    if len(q) < min_chars:
        return ResolveResult(ok=False, section_id=sid, reason="none", prior_section_id=prior)

    cache_key = (tenant, str(document_id))
    if cache_key not in cache:
        sections = await client.list_sections(
            ListSectionsRequest(
                tenant_id=tenant,
                document_id=document_id,
            )
        )
        cache[cache_key] = [
            s for s in sections if _is_parent_chunk(s) and _parent_text(s)
        ]
    parents = cache[cache_key]
    matches = [p for p in parents if quote_matches(q, _parent_text(p))]
    if len(matches) == 1:
        chosen = matches[0]
        chosen_sid = (chosen.section_id or "").strip()
        return ResolveResult(
            ok=True,
            section_id=chosen_sid,
            reason="unique_quote_match",
            prior_section_id=prior,
            text=_parent_text(chosen),
        )
    if len(matches) > 1:
        return ResolveResult(
            ok=False,
            section_id=sid,
            reason="ambiguous",
            prior_section_id=prior,
        )
    return ResolveResult(ok=False, section_id=sid, reason="none", prior_section_id=prior)


def resolve_meta_from_result(
    result: ResolveResult,
    *,
    side: str = "policy",
) -> dict[str, Any]:
    """Audit meta when a remap occurred (or empty-section classification helpers)."""
    meta: dict[str, Any] = {}
    if result.prior_section_id:
        if (side or "").strip().lower() == "contract":
            meta["prior_contract_section_id"] = result.prior_section_id
        else:
            meta["prior_policy_section_id"] = result.prior_section_id
    if result.ok and result.reason not in ("exact", "ok"):
        meta["grounding_section_resolved_to"] = result.section_id
        meta["grounding_section_resolve_reason"] = result.reason
    elif not result.ok and result.reason == "ambiguous":
        meta["grounding_section_resolve_reason"] = "ambiguous"
    return meta
