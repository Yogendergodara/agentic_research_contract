"""FG1 — Prefer top DPA/Privacy catalog doc for data-topic obligation compares.

Production-safe: default OFF. When ON, normal compare path filters hits to the
preferred privacy/DPA document only. Empty preferred hits → caller should IPC
(no fallback to Product-Specific / Third-Party Code wrong-doc text).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from review_agent.schemas.routing_plan import CatalogMatchResult

PreferOutcome = Literal["unchanged", "preferred", "empty_ipc"]

# v1 / FG2 allowlist — exclude bare data_retention and data_subject_rights
# (PHI/BAA often true-gap / junk NC if forced onto DPA).
_ALLOWLIST_DIMS: frozenset[str] = frozenset(
    {
        "data_processing",
        "privacy",
        "subprocessor",
        "sub_processing",
    }
)

_PRIVACY_REF_NEEDLES: tuple[str, ...] = (
    "data-processing",
    "data_processing",
    "dpa",
    "privacy-policy",
    "privacy_policy",
)
_PRIVACY_TITLE_NEEDLES: tuple[str, ...] = (
    "data processing",
    "dpa",
    "privacy policy",
    "privacy statement",
    "privacy information",
)
_PRIVACY_TOPICS: frozenset[str] = frozenset(
    {
        "data_processing",
        "sub_processing",
        "subprocessor",
        "data_subject_rights",
        "privacy",
        "privacy_rights",
    }
)


@dataclass(frozen=True)
class PreferCatalogHitsResult:
    hits: list[Any]
    outcome: PreferOutcome
    preferred_doc_id: str = ""
    preferred_title: str = ""


def dimension_in_prefer_allowlist(
    *,
    obligation_type: str = "",
    concepts: list[str] | None = None,
) -> bool:
    """True when obligation looks like a recoverable data/privacy false-gap dim."""
    tokens: set[str] = set()
    raw = (obligation_type or "").strip().lower().replace("-", "_").replace(" ", "_")
    if raw:
        tokens.add(raw)
    for concept in concepts or []:
        c = str(concept or "").strip().lower().replace("-", "_").replace(" ", "_")
        if c:
            tokens.add(c)
    return bool(tokens & _ALLOWLIST_DIMS)


def _norm(text: str) -> str:
    return " ".join((text or "").lower().replace("_", " ").replace("-", " ").split())


def is_privacy_or_dpa_policy(
    *,
    title: str = "",
    policy_ref: str = "",
    topics: list[str] | None = None,
) -> bool:
    """Tenant-agnostic DPA / privacy policy detector."""
    ref = _norm(policy_ref).replace(" ", "")
    for needle in _PRIVACY_REF_NEEDLES:
        if needle.replace("-", "").replace("_", "") in ref.replace(" ", ""):
            return True
    title_n = _norm(title)
    for needle in _PRIVACY_TITLE_NEEDLES:
        if needle in title_n:
            return True
    for topic in topics or []:
        t = str(topic or "").strip().lower().replace("-", "_").replace(" ", "_")
        if t in _PRIVACY_TOPICS:
            return True
    return False


def _policy_fields(pol: Any) -> tuple[str, str, str, list[str]]:
    if isinstance(pol, dict):
        doc_id = str(pol.get("document_id") or "").strip()
        title = str(pol.get("title") or "").strip()
        policy_ref = str(pol.get("policy_ref") or "").strip()
        meta = pol.get("metadata") if isinstance(pol.get("metadata"), dict) else {}
    else:
        doc_id = str(getattr(pol, "document_id", "") or "").strip()
        title = str(getattr(pol, "title", "") or "").strip()
        policy_ref = str(getattr(pol, "policy_ref", "") or "").strip()
        meta = getattr(pol, "metadata", None)
        meta = meta if isinstance(meta, dict) else {}
    profile = meta.get("catalog_profile") if isinstance(meta.get("catalog_profile"), dict) else {}
    topics = [str(t) for t in (profile.get("topics") or []) if str(t).strip()]
    return doc_id, title, policy_ref, topics


# RW1/RW1b — consent retrieve bias allowlist (exact type OR strict text gate).
_CONSENT_RETRIEVE_BIAS_TYPES = frozenset({"consent"})

# High-precision queries aimed at customer consent / disclosure warranties (DPA-style).
CONSENT_PRIVACY_BIAS_QUERIES: tuple[str, ...] = (
    "customer obtained all consents and rights necessary to process personal data",
    "customer provided notice and obtained consents for processing personal data",
    "customer made all disclosures consents necessary under privacy law",
)

# Strict text gate for type-drift (e.g. 6-o0 typed "general" but consent warranty).
_CONSENT_TEXT_NEEDLE = ("consent", "consents")
_CONSENT_TEXT_DATA = ("customer data", "personal data", "disclosure", "disclosures")
_CONSENT_TEXT_DUTY = (
    "customer must",
    "customer shall",
    "customer ensures",
    "customer ensure",
    "obtained all consents",
    "obtain all consents",
    "obtained consents",
    "obtain consents",
)
# Reject obvious commercial park topics even if "consent" appears in noise.
_CONSENT_TEXT_PARK = (
    "taxes generally",
    "indemnification by",
    "limitation of liability",
    "assignment .",
    "changes to this agreement",
)


def _consent_warranty_text_gate(obligation_text: str = "") -> bool:
    """True only for customer consent/disclosure warranties (RW1b; no dim/concept drift)."""
    text = " ".join((obligation_text or "").lower().split())
    if not text:
        return False
    if any(park in text for park in _CONSENT_TEXT_PARK):
        return False
    has_consent = any(n in text for n in _CONSENT_TEXT_NEEDLE)
    has_data = any(n in text for n in _CONSENT_TEXT_DATA)
    has_duty = any(n in text for n in _CONSENT_TEXT_DUTY)
    return bool(has_consent and has_data and has_duty)


def consent_retrieve_bias_allowlisted(
    obligation_type: str = "",
    obligation_text: str = "",
) -> bool:
    """Allow exact consent type, or strict customer-consent warranty text (RW1b)."""
    raw = (obligation_type or "").strip().lower().replace("-", "_").replace(" ", "_")
    if raw in _CONSENT_RETRIEVE_BIAS_TYPES:
        return True
    return _consent_warranty_text_gate(obligation_text)


def list_privacy_dpa_candidate_ids(
    match: CatalogMatchResult,
    indexed_policies: list[Any] | None,
) -> list[str]:
    """Return Privacy/DPA doc ids among catalog candidates (score-desc, stable)."""
    by_id: dict[str, tuple[str, str, list[str]]] = {}
    for pol in indexed_policies or []:
        doc_id, title, policy_ref, topics = _policy_fields(pol)
        if doc_id:
            by_id[doc_id] = (title, policy_ref, topics)

    scored: list[tuple[float, str]] = []
    for doc_id in match.candidate_doc_ids or []:
        did = str(doc_id).strip()
        if not did:
            continue
        title, policy_ref, topics = by_id.get(did, ("", "", []))
        if not is_privacy_or_dpa_policy(title=title, policy_ref=policy_ref, topics=topics):
            continue
        score = float((match.candidate_scores or {}).get(did, 0.0) or 0.0)
        scored.append((score, did))

    scored.sort(key=lambda row: (-row[0], row[1]))
    return [did for _score, did in scored]


def resolve_preferred_privacy_doc_id(
    match: CatalogMatchResult,
    indexed_policies: list[Any] | None,
) -> tuple[str, str]:
    """Return (doc_id, title) for top-scoring DPA/Privacy among catalog candidates."""
    by_id: dict[str, tuple[str, str, list[str]]] = {}
    for pol in indexed_policies or []:
        doc_id, title, policy_ref, topics = _policy_fields(pol)
        if doc_id:
            by_id[doc_id] = (title, policy_ref, topics)

    privacy_ids = list_privacy_dpa_candidate_ids(match, indexed_policies)
    if not privacy_ids:
        return "", ""
    doc_id = privacy_ids[0]
    title, _policy_ref, _topics = by_id.get(doc_id, ("", "", []))
    return doc_id, title


def prefer_catalog_privacy_hits(
    hits: list[Any],
    *,
    match: CatalogMatchResult,
    obligation_type: str = "",
    concepts: list[str] | None = None,
    indexed_policies: list[Any] | None = None,
    enabled: bool = False,
) -> PreferCatalogHitsResult:
    """Filter hits to top DPA/Privacy catalog doc when allowlisted (FG1)."""
    if not enabled:
        return PreferCatalogHitsResult(hits=list(hits), outcome="unchanged")
    if not dimension_in_prefer_allowlist(
        obligation_type=obligation_type,
        concepts=concepts,
    ):
        return PreferCatalogHitsResult(hits=list(hits), outcome="unchanged")

    preferred_id, preferred_title = resolve_preferred_privacy_doc_id(
        match, indexed_policies
    )
    if not preferred_id:
        return PreferCatalogHitsResult(hits=list(hits), outcome="unchanged")

    filtered = [
        hit
        for hit in hits
        if str(getattr(getattr(hit, "parent_chunk", None), "document_id", "") or "")
        == preferred_id
    ]
    if not filtered:
        return PreferCatalogHitsResult(
            hits=[],
            outcome="empty_ipc",
            preferred_doc_id=preferred_id,
            preferred_title=preferred_title,
        )
    return PreferCatalogHitsResult(
        hits=filtered,
        outcome="preferred",
        preferred_doc_id=preferred_id,
        preferred_title=preferred_title,
    )
