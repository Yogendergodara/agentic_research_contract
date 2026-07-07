"""Post-extract obligation deduplication (VRA-5)."""

from __future__ import annotations

import re
from collections import defaultdict

from review_agent.schemas.obligation import ContractObligation

_SUBSTANTIVE_DUTY_RE = re.compile(r"(?i)\bshall\b|\bmust\b|\bwill\s+pay\b|\bliable\b")


def _normalize_text(text: str) -> str:
    return " ".join((text or "").strip().lower().split())


def _texts_overlap(left: str, right: str) -> bool:
    a = _normalize_text(left)
    b = _normalize_text(right)
    if not a or not b:
        return False
    if a == b:
        return True
    shorter, longer = (a, b) if len(a) <= len(b) else (b, a)
    if len(shorter) < 24:
        return shorter in longer
    return shorter in longer or longer in shorter


def _obligation_rank(ob: ContractObligation) -> tuple[int, int, int]:
    source_rank = 0 if ob.extract_source == "llm" else 1
    boilerplate_rank = 1 if ob.is_boilerplate else 0
    return (boilerplate_rank, source_rank, -len(ob.text or ""))


def dedupe_obligations_by_span(
    obligations: list[ContractObligation],
) -> tuple[list[ContractObligation], int]:
    """Collapse duplicate/nested obligations within the same section."""
    by_section: dict[str, list[ContractObligation]] = defaultdict(list)
    for ob in obligations:
        by_section[ob.section_id].append(ob)

    kept: list[ContractObligation] = []
    removed = 0
    for group in by_section.values():
        group.sort(key=_obligation_rank)
        section_kept: list[ContractObligation] = []
        for candidate in group:
            if candidate.is_boilerplate and any(
                not existing.is_boilerplate for existing in section_kept
            ):
                removed += 1
                continue
            if any(
                _texts_overlap(candidate.text, existing.text) for existing in section_kept
            ):
                removed += 1
                continue
            section_kept.append(candidate)
        kept.extend(section_kept)

    kept.sort(key=lambda item: item.obligation_id)
    return kept, removed


def obligation_has_substantive_duties(text: str) -> bool:
    """True when obligation text carries enforceable duties (not title-only)."""
    body = (text or "").strip()
    return bool(_SUBSTANTIVE_DUTY_RE.search(body)) and len(body) >= 40
