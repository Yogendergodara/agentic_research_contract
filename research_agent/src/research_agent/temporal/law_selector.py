"""Temporal legal reasoning — applicable statute selection by event date."""

from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path

from research_agent.config import config as app_config
from research_agent.validation.models import ApplicableLaws, ResolvedEntity

_TIMELINE_PATH = Path(__file__).resolve().parent / "statute_timeline.json"

_CRIMINAL_CUTOFF = date(2024, 7, 1)


def _load_timeline() -> dict:
    if _TIMELINE_PATH.is_file():
        return json.loads(_TIMELINE_PATH.read_text(encoding="utf-8"))
    return {}


def _parse_date(text: str | None) -> date | None:
    if not text:
        return None
    text = text.strip()
    for fmt in ("%Y-%m-%d", "%Y-%m", "%Y"):
        try:
            parts = text.split("-")
            if fmt == "%Y":
                return date(int(parts[0]), 1, 1)
            if fmt == "%Y-%m":
                return date(int(parts[0]), int(parts[1]), 1)
            return date.fromisoformat(text)
        except (ValueError, IndexError):
            continue
    return None


def extract_event_date(
    brief: str,
    user_query: str = "",
    resolved: ResolvedEntity | None = None,
) -> str | None:
    """Extract offence/event date from brief, query, or entity hint."""
    if resolved and resolved.temporal_hint:
        return resolved.temporal_hint

    combined = f"{user_query} {brief}"
    # YYYY-MM-DD or YYYY-MM
    m = re.search(r"\b(20\d{2}|19\d{2})-(0[1-9]|1[0-2])(?:-(0[1-9]|[12]\d|3[01]))?\b", combined)
    if m:
        return m.group(0)
    # Month YYYY
    months = (
        "january", "february", "march", "april", "may", "june",
        "july", "august", "september", "october", "november", "december",
    )
    m2 = re.search(
        rf"\b({'|'.join(months)})\s+(20\d{{2}}|19\d{{2}})\b",
        combined,
        re.IGNORECASE,
    )
    if m2:
        month_map = {m: i for i, m in enumerate(months, 1)}
        month_name = m2.group(1).lower()
        year = int(m2.group(2))
        return f"{year}-{month_map[month_name]:02d}"
    # Bare year near offence keywords
    m3 = re.search(
        r"\b(offence|offense|incident|accident|occurred|committed|before|after)\b.{0,40}\b(20\d{2}|19\d{2})\b",
        combined,
        re.IGNORECASE,
    )
    if m3:
        return m3.group(2)
    return None


def select_applicable_law(
    event_date_str: str | None,
    domain: str = "criminal",
) -> ApplicableLaws:
    """Select applicable Indian statutes based on event date."""
    if not app_config.ENABLE_TEMPORAL_LAW:
        return ApplicableLaws(reasoning="Temporal law selection disabled.")

    timeline = _load_timeline()
    event_date = _parse_date(event_date_str)

    if domain not in ("criminal", "statutory", "general"):
        return ApplicableLaws(
            event_date=event_date_str,
            reasoning="Non-criminal domain — temporal criminal code swap not applied.",
            confidence=70.0,
        )

    if event_date is None:
        return ApplicableLaws(
            reasoning=(
                "Event date not identified. Default to post-2024 codes only if offence "
                "clearly occurred after 1 July 2024; otherwise prefer IPC/CrPC/Evidence Act."
            ),
            applicable_statutes=["IPC", "CrPC", "Indian Evidence Act"],
            excluded_statutes=["BNS", "BNSS", "BSA"],
            confidence=50.0,
        )

    criminal_reforms = timeline.get("criminal_code_reform", {})
    cutoff = _parse_date(criminal_reforms.get("effective_date", "2024-07-01")) or _CRIMINAL_CUTOFF

    if event_date < cutoff:
        return ApplicableLaws(
            event_date=event_date_str,
            applicable_statutes=["IPC", "CrPC", "Indian Evidence Act", "Juvenile Justice Act"],
            excluded_statutes=["BNS", "BNSS", "BSA"],
            reasoning=(
                f"Event date {event_date_str} is before BNS/BNSS/BSA effective date "
                f"({cutoff.isoformat()}). Apply IPC/CrPC/Evidence Act."
            ),
            confidence=95.0,
        )

    return ApplicableLaws(
        event_date=event_date_str,
        applicable_statutes=["BNS", "BNSS", "BSA", "Juvenile Justice Act"],
        excluded_statutes=["IPC", "CrPC", "Indian Evidence Act"],
        reasoning=(
            f"Event date {event_date_str} is on/after {cutoff.isoformat()}. "
            "Apply BNS/BNSS/BSA unless transitional provisions say otherwise."
        ),
        confidence=90.0,
    )


def format_applicable_law_block(laws: ApplicableLaws | None) -> str:
    if not laws or not laws.applicable_statutes:
        return ""
    parts = [
        "## Applicable Law (temporal)",
        f"Event date: {laws.event_date or 'unknown'}",
        f"Apply: {', '.join(laws.applicable_statutes)}",
    ]
    if laws.excluded_statutes:
        parts.append(f"Do NOT apply (wrong era): {', '.join(laws.excluded_statutes)}")
    if laws.reasoning:
        parts.append(laws.reasoning)
    return "\n".join(parts)


_CRIMINAL_CODE_RE = re.compile(
    r"\b(ipc|crpc|iea|bns|bnss|bsa|indian\s+penal\s+code|code\s+of\s+criminal\s+procedure|"
    r"indian\s+evidence\s+act|bharatiya\s+nyaya\s+sanhita|"
    r"bharatiya\s+nagarik\s+suraksha\s+sanhita|bharatiya\s+sakshya\s+adhiniyam)\b",
    re.IGNORECASE,
)

DUAL_ERA_NOTE = (
    "## Applicable Law (temporal)\n"
    "No event date was given. The BNS/BNSS/BSA (in force since 1 July 2024) replaced "
    "the IPC/CrPC/Indian Evidence Act; offences and proceedings arising before that "
    "date remain governed by the old codes.\n"
    "Answer under the CURRENT law (BNS/BNSS/BSA) and give the corresponding old-code "
    "provision — or the reverse when the user cites an old-code section — clearly "
    "labelling which code each section number belongs to."
)


def format_law_guidance(laws: ApplicableLaws | None, user_query: str) -> str:
    """Era guidance for the normal-mode brief.

    A confident era block only when an event date anchored the selection; a
    both-eras note when the query names a criminal code but no date; nothing
    otherwise — the date-less default (prefer IPC/CrPC) is a presumption for
    litigation over past events and would mislead present-day doctrinal
    questions if injected unconditionally.
    """
    if not app_config.ENABLE_TEMPORAL_LAW:
        return ""
    if laws and laws.event_date and laws.applicable_statutes and laws.confidence >= 90:
        return format_applicable_law_block(laws)
    if _CRIMINAL_CODE_RE.search(user_query or ""):
        return DUAL_ERA_NOTE
    return ""
