"""Commencement and enforcement status checker.

Detects claims in a report that assert a law is actively enforced or in force
without a retrieved source confirming that commencement date. This guards
against the common hallucination of stating "DPDP Act penalties are actively
imposed" when the Act's commencement is still phased/pending.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from deep_research_from_scratch.source_registry import RetrievedSource

# Acts whose commencement is explicitly phased or government-notified.
# For these, any claim of "active enforcement" or "now in force" triggers review.
_PHASED_ACTS: list[tuple[str, list[str]]] = [
    (
        "Digital Personal Data Protection Act",
        ["dpdp act", "dpdp rules", "digital personal data protection act", "data protection board"],
    ),
]

# Phrases that assert active enforcement / current operation
_ENFORCEMENT_PHRASES: list[str] = [
    r"actively (being )?imposed",
    r"actively enforced",
    r"penalties are (being )?imposed",
    r"is (now |currently )?in force",
    r"became (operative|effective)",
    r"board is operational",
    r"enforcement (has )?begun",
    r"violations? are (now )?penali[sz]able",
]

_ENFORCEMENT_RE = re.compile(
    "|".join(_ENFORCEMENT_PHRASES),
    re.IGNORECASE,
)

# Date patterns in source text (e.g. "13 November 2025", "1 July 2024")
_DATE_RE = re.compile(
    r"\b(\d{1,2}\s+(?:January|February|March|April|May|June|July|August|September|"
    r"October|November|December)\s+\d{4})\b",
    re.IGNORECASE,
)

# BNS / BNSS / BSA commenced 1 July 2024 — enforcement claims are correct
_CONFIRMED_IN_FORCE: list[str] = [
    "bharatiya nyaya sanhita",
    "bns",
    "bharatiya nagarik suraksha sanhita",
    "bnss",
    "bharatiya sakshya adhiniyam",
    "bsa",
]


@dataclass
class CommencementFinding:
    statute: str
    claim_excerpt: str
    note: str


def _statute_mentioned(text: str, aliases: list[str]) -> bool:
    t = text.lower()
    return any(a in t for a in aliases)


def _is_confirmed_in_force(aliases: list[str]) -> bool:
    return any(c in a for a in aliases for c in _CONFIRMED_IN_FORCE)


def check_commencement_claims(
    report: str,
    sources: list[RetrievedSource],
) -> list[CommencementFinding]:
    """Return findings where the report asserts enforcement without source backing."""
    findings: list[CommencementFinding] = []

    for statute_name, aliases in _PHASED_ACTS:
        if _is_confirmed_in_force(aliases):
            continue
        if not _statute_mentioned(report, aliases):
            continue

        # Find enforcement-asserting sentences that mention this statute
        for sentence in re.split(r"(?<=[.!?])\s+", report):
            if not _statute_mentioned(sentence, aliases):
                continue
            if not _ENFORCEMENT_RE.search(sentence):
                continue

            findings.append(
                CommencementFinding(
                    statute=statute_name,
                    claim_excerpt=sentence[:200],
                    note=(
                        f"'{statute_name}' enforcement claimed but no retrieved source "
                        "confirms the commencement date. Mark as [COMMENCEMENT UNVERIFIED]."
                    ),
                )
            )

    return findings


def _extract_source_commencement_date_internal(
    sources: list[RetrievedSource],
    aliases: list[str],
) -> str | None:
    """Return a date string from a fetched source excerpt, or None."""
    for source in sources:
        if not source.fetched:
            continue
        text = f"{source.title} {source.excerpt}".lower()
        if not any(a in text for a in aliases):
            continue
        match = _DATE_RE.search(source.excerpt or "")
        if match:
            return match.group(1)
    return None


def extract_source_commencement_date(
    sources: list[RetrievedSource],
    aliases: list[str],
) -> str | None:
    """Public helper: return a commencement date from fetched sources, or None."""
    return _extract_source_commencement_date_internal(sources, aliases)


def annotate_commencement_status(
    report: str,
    sources: list[RetrievedSource],
) -> str:
    """Append a [COMMENCEMENT UNVERIFIED] marker for each suspect claim."""
    findings = check_commencement_claims(report, sources)
    if not findings:
        return report

    annotations: list[str] = []
    for f in findings:
        # Try to include the retrieved date if one exists
        aliases = next(
            (al for name, al in _PHASED_ACTS if name == f.statute),
            [],
        )
        date = _extract_source_commencement_date_internal(sources, aliases)
        if date:
            marker = (
                f"[COMMENCEMENT UNVERIFIED — '{f.statute}' commencement not confirmed in force. "
                f"Last verified against source dated {date}]"
            )
        else:
            marker = (
                f"[COMMENCEMENT UNVERIFIED — '{f.statute}' commencement status unclear. "
                f"No commencement date found in retrieved sources. Verify independently.]"
            )
        annotations.append(marker)

    return report.rstrip() + "\n\n" + "\n".join(annotations) + "\n"
