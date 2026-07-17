"""Deterministic routing topic gate (W5b-2 Slice-0).

Dump and (later) Slice-1b must call the same function — no forked heuristics.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# Domain id → (obligation/dim trigger regex, title substrings)
_DOMAIN_SPECS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    (
        "privacy",
        r"privacy|personal data|gdpr|\bdpa\b|data subject|\bpii\b",
        ("privacy", "data processing", "dpa", "personal data"),
    ),
    (
        "security",
        r"security|infosec|encryption|access control|incident",
        ("security", "information security", "incident", "acceptable use"),
    ),
    (
        "confidentiality",
        r"confidential|non[- ]disclosure|\bnda\b",
        ("confidential", "non-disclosure", "nda"),
    ),
    (
        "payment",
        r"payment|invoice|\bfee\b|pricing|subscription",
        ("payment", "invoice", "pricing", "procurement"),
    ),
    (
        "termination",
        r"terminat|expiration|wind[- ]down",
        ("termination", "term and", "expiration"),
    ),
    (
        "liability",
        r"liabilit|indemnif|damages|limitation of",
        ("liability", "indemnif", "mdsa", "defense of claims"),
    ),
    (
        "notices",
        r"\bnotice\b|notify|notification",
        ("notice",),
    ),
    (
        "governing_law",
        r"governing law|jurisdiction|\bvenue\b",
        ("governing", "government", "amendment"),
    ),
    (
        "vendor",
        r"vendor|supplier|subcontract",
        ("vendor", "procurement", "playbook"),
    ),
    (
        "ip",
        r"intellectual property|copyright|trademark|source code",
        ("copyright", "trademark", "third-party", "code"),
    ),
)

_TOP_N_TITLES = 3


@dataclass(frozen=True)
class TopicGateResult:
    match: bool
    reason: str
    obl_domains: tuple[str, ...]
    title_domains: tuple[str, ...]


def _obl_domains(blob: str) -> list[str]:
    found: list[str] = []
    for domain_id, pattern, _titles in _DOMAIN_SPECS:
        if re.search(pattern, blob, flags=re.IGNORECASE):
            found.append(domain_id)
    return found


def _title_domains(titles_blob: str) -> list[str]:
    lower = titles_blob.lower()
    found: list[str] = []
    for domain_id, _pattern, title_tokens in _DOMAIN_SPECS:
        if any(token in lower for token in title_tokens):
            found.append(domain_id)
    return found


def evaluate_topic_gate(
    *,
    obligation_text: str = "",
    section_title: str = "",
    dimension: str = "",
    candidate_titles: list[str] | None = None,
) -> TopicGateResult:
    """Pinned Slice-0 topic gate (domain overlap only for positive match)."""
    blob = " ".join(
        part.strip()
        for part in (obligation_text or "", section_title or "", dimension or "")
        if part and str(part).strip()
    ).lower()
    obl = _obl_domains(blob)
    if not obl:
        return TopicGateResult(
            match=False,
            reason="no_domain_signal",
            obl_domains=(),
            title_domains=(),
        )

    titles = [str(t).strip() for t in (candidate_titles or []) if str(t).strip()]
    titles = titles[:_TOP_N_TITLES]
    if not titles:
        return TopicGateResult(
            match=False,
            reason="no_candidates",
            obl_domains=tuple(obl),
            title_domains=(),
        )

    titles_blob = " ".join(titles).lower()
    title_doms = _title_domains(titles_blob)
    overlap = sorted(set(obl) & set(title_doms))
    if overlap:
        return TopicGateResult(
            match=True,
            reason="domain_overlap",
            obl_domains=tuple(obl),
            title_domains=tuple(title_doms),
        )
    return TopicGateResult(
        match=False,
        reason="domain_mismatch",
        obl_domains=tuple(obl),
        title_domains=tuple(title_doms),
    )


def is_off_topic(result: TopicGateResult) -> bool:
    return result.reason == "domain_mismatch"


def is_positive_topic_match(result: TopicGateResult) -> bool:
    """Recoverable / Slice-1b topic pass — domain_overlap only."""
    return result.match and result.reason == "domain_overlap"
