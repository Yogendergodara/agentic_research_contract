"""Deterministic product_family resolve + allow-set (ingest stamp + review fence).

No LLM here. Ingest LLM may propose a family; this module clamps/fallbacks.
Tenant-agnostic — no Atlassian-only branches.
"""

from __future__ import annotations

import re
from typing import Literal

ProductFamily = Literal[
    "core",
    "platform",
    "ai",
    "advisory",
    "government",
    "third_party",
    "unknown",
]

PRODUCT_FAMILIES: frozenset[str] = frozenset(
    {"core", "platform", "ai", "advisory", "government", "third_party", "unknown"}
)

# Hard-fenced when not in section/obligation allow-set (v1).
RESTRICTED_PRODUCT_FAMILIES: frozenset[str] = frozenset(
    {"ai", "advisory", "government", "third_party"}
)

DEFAULT_ALLOW_FAMILIES: frozenset[str] = frozenset({"core", "platform", "unknown"})

_AI_TITLE = re.compile(
    r"\b(ai\s+terms|ai\s+offerings?|generative\s+ai|artificial\s+intelligence\s+terms)\b",
    re.I,
)
_ADVISORY_TITLE = re.compile(
    r"\b(advisory\s+services(\s+policy)?|professional\s+services\s+policy)\b",
    re.I,
)
_GOVERNMENT_TITLE = re.compile(
    r"\b(government\s+amendment|public[\s-]?sector\s+amendment|gov(ernment)?\s+addendum)\b",
    re.I,
)
_THIRD_PARTY_TITLE = re.compile(
    r"\b(third[\s-]?party\s+code|marketplace\s+terms|partner\s+terms)\b",
    re.I,
)
_PLATFORM_TITLE = re.compile(
    r"\b("
    r"data\s+processing\s+addendum|\bdpa\b|privacy\s+policy|"
    r"security\s+measures|acceptable\s+use(\s+policy)?|\baup\b"
    r")\b",
    re.I,
)
_CORE_TITLE = re.compile(
    r"\b(customer\s+agreement|master\s+services?\s+agreement|\bmsa\b|"
    r"software\s+license\s+agreement|order\s+form)\b",
    re.I,
)

# Section/obligation body cues (section-local allow).
_AI_CUE = re.compile(
    r"\b(ai\s+terms|ai\s+offerings?|generative\s+ai|machine\s+learning\s+model)\b",
    re.I,
)
_ADVISORY_CUE = re.compile(
    r"\b(advisory\s+services?|advisory\s+services\s+representative)\b",
    re.I,
)
_GOVERNMENT_CUE = re.compile(
    r"\b(government\s+amendment|public[\s-]?sector|government\s+customer)\b",
    re.I,
)
_THIRD_PARTY_CUE = re.compile(
    r"\b(third[\s-]?party\s+(?:code|products?)|open[\s-]?source\s+components?|marketplace)\b",
    re.I,
)


def normalize_product_family(value: object) -> ProductFamily:
    """Clamp arbitrary LLM/string output to the closed enum."""
    raw = str(value or "").strip().lower().replace("-", "_").replace(" ", "_")
    aliases = {
        "gov": "government",
        "govt": "government",
        "thirdparty": "third_party",
        "3rd_party": "third_party",
        "dpa": "platform",
        "privacy": "platform",
        "security": "platform",
        "aup": "platform",
    }
    raw = aliases.get(raw, raw)
    if raw in PRODUCT_FAMILIES:
        return raw  # type: ignore[return-value]
    return "unknown"


def resolve_product_family_fallback(document_title: str) -> ProductFamily:
    """Deterministic title → family (all tenants). Used when LLM omits/fails."""
    title = (document_title or "").strip()
    if not title:
        return "unknown"
    if _AI_TITLE.search(title):
        return "ai"
    if _ADVISORY_TITLE.search(title):
        return "advisory"
    if _GOVERNMENT_TITLE.search(title):
        return "government"
    if _THIRD_PARTY_TITLE.search(title):
        return "third_party"
    if _PLATFORM_TITLE.search(title):
        return "platform"
    if _CORE_TITLE.search(title):
        return "core"
    return "unknown"


def resolve_product_family(
    *,
    document_title: str = "",
    metadata: dict | None = None,
    llm_value: object | None = None,
) -> ProductFamily:
    """Resolution order: explicit metadata → LLM proposal → title fallback → unknown."""
    meta = metadata or {}
    stamped = meta.get("product_family")
    if stamped is not None and str(stamped).strip():
        return normalize_product_family(stamped)
    if llm_value is not None and str(llm_value).strip():
        family = normalize_product_family(llm_value)
        if family != "unknown":
            return family
    return resolve_product_family_fallback(document_title)


def allowed_families_for_text(*, title: str = "", body: str = "") -> frozenset[str]:
    """Section-local allow-set. Never scan full-contract incorporation lists here."""
    allow = set(DEFAULT_ALLOW_FAMILIES)
    blob = f"{title or ''}\n{body or ''}"
    if not blob.strip():
        return frozenset(allow)
    if _AI_CUE.search(blob):
        allow.add("ai")
    if _ADVISORY_CUE.search(blob):
        allow.add("advisory")
    if _GOVERNMENT_CUE.search(blob):
        allow.add("government")
    if _THIRD_PARTY_CUE.search(blob):
        allow.add("third_party")
    return frozenset(allow)


def is_product_family_incompatible(
    policy_family: str,
    allow_set: frozenset[str] | set[str],
) -> bool:
    """True when a restricted satellite is used outside the allow-set."""
    family = normalize_product_family(policy_family)
    if family not in RESTRICTED_PRODUCT_FAMILIES:
        return False
    return family not in allow_set
