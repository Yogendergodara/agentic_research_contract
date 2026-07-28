"""A-H5 shadow telemetry — log-only, no behavior change.

Captures PLAYBOOK-B / routing-skip signals for later counsel/Phase B work.
"""

from __future__ import annotations

import logging
from typing import Any, Iterable

logger = logging.getLogger(__name__)

_PRIVACY_SECURITY_MARKERS = (
    "privacy",
    "security",
    "incident",
    "information security",
    "data protection",
    "data privacy",
)

_COMMERCIAL_SECTION_MARKERS = (
    "payment",
    "fee",
    "liability",
    "indemn",
    "force_majeure",
    "entire_agreement",
    "dispute",
    "termination",
    "governing",
    "warranty",
    "sla",
)


def _looks_privacy_security(title: str) -> bool:
    lowered = title.lower()
    return any(marker in lowered for marker in _PRIVACY_SECURITY_MARKERS)


def _looks_commercial_section(section_ref: str) -> bool:
    lowered = section_ref.lower()
    return any(marker in lowered for marker in _COMMERCIAL_SECTION_MARKERS)


def emit_ah5_shadow_event(
    *,
    tenant_id: str,
    section_ref: str,
    evidence_reason: str,
    candidate_titles: Iterable[str],
    hit_count: int | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Emit a structured shadow event; never raises into the review path."""
    titles = [str(t) for t in candidate_titles if str(t).strip()]
    privacy_hits = [t for t in titles if _looks_privacy_security(t)]
    commercial = _looks_commercial_section(section_ref)
    event = {
        "telemetry": "a_h5_shadow",
        "tenant_id": tenant_id,
        "section_ref": section_ref,
        "evidence_reason": evidence_reason,
        "candidate_count": len(titles),
        "hit_count": hit_count,
        "commercial_section": commercial,
        "privacy_security_candidate_count": len(privacy_hits),
        "suspected_playbook_b": bool(commercial and privacy_hits),
        "candidate_titles_sample": titles[:5],
    }
    if extra:
        event["extra"] = extra
    try:
        logger.info("a_h5_shadow %s", event)
    except Exception:  # noqa: BLE001
        pass
    return event
