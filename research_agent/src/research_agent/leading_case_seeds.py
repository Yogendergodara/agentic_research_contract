"""Topic → leading-case search seeds for reliable retrieval of doctrinal staples."""

from __future__ import annotations

import re

# (topic pattern, case search terms to prepend)
LEADING_CASE_TOPIC_SEEDS: list[tuple[re.Pattern[str], list[str]]] = [
    (
        re.compile(
            r"\b(?:video\s*-?\s*conferenc\w*|remote\s+witness|witness\s+examination\s+via|"
            r"virtual\s+hearing|vc\s+evidence)\b",
            re.IGNORECASE,
        ),
        ["Praful B. Desai", "Praful B Desai v State of Maharashtra"],
    ),
    (
        re.compile(
            r"\b(liquidated\s+damages|section\s+74|§\s*74|ld\s+clause|"
            r"genuine\s+pre[- ]estimate|penalty\s+clause)\b",
            re.IGNORECASE,
        ),
        ["Kailash Nath Associates", "Kailash Nath Associates v DDA"],
    ),
    (
        re.compile(
            r"\b(guarantor|guarantee|moratorium|personal\s+guarantor|"
            r"ibc\s+guarantee|section\s+14\s+ibc)\b",
            re.IGNORECASE,
        ),
        [
            "SBI v Ramakrishnan",
            "State Bank of India v V. Ramakrishnan",
            "Lalit Kumar Jain",
            "Lalit Kumar Jain v Union of India",
        ],
    ),
    (
        re.compile(
            r"\b(live-?in\s+(?:relationship|partner)|relationship\s+in\s+the\s+nature\s+of\s+marriage|"
            r"maintenance.{0,40}live-?in)\b",
            re.IGNORECASE,
        ),
        [
            "D. Velusamy",
            "D Velusamy v D Patchaiammal",
            "Indra Sarma",
            "Indra Sarma v V.K.V. Sarma",
        ],
    ),
    (
        re.compile(
            r"\b(promissory\s+estoppel|promissory\s+estopel)\b",
            re.IGNORECASE,
        ),
        [
            "Motilal Padampat",
            "Motilal Padampat Sugar Mills v State of Uttar Pradesh",
        ],
    ),
    (
        re.compile(
            r"\b(implead|necessary\s+part(?:y|ies)|proper\s+part(?:y|ies))\b",
            re.IGNORECASE,
        ),
        [
            "Razia Begum",
            "Razia Begum v Sahebzadi Anwar Begum",
        ],
    ),
    (
        re.compile(
            r"\b(foreign\s+(?:governing\s+)?law|foreign\s+seat|choose\s+foreign|"
            r"indian\s+parties.{0,40}(?:foreign|singapore|london)|"
            r"party\s+autonomy.{0,40}seat)\b",
            re.IGNORECASE,
        ),
        [
            "PASL Wind Solutions",
            "PASL Wind Solutions v GE Power Conversion",
        ],
    ),
    (
        re.compile(
            r"\b(force\s+majeure|covid.{0,30}(lockdown|force)|change\s+in\s+law|"
            r"frustration\s+of\s+contract)\b",
            re.IGNORECASE,
        ),
        [
            "Energy Watchdog",
            "Energy Watchdog v CERC",
            "Halliburton Offshore",
            "Halliburton Offshore Services v Vedanta",
        ],
    ),
]


def leading_case_search_terms(query: str) -> list[str]:
    """Return indiankanoon-friendly leading-case terms for the current query topic."""
    text = query or ""
    found: list[str] = []
    seen: set[str] = set()
    for pattern, terms in LEADING_CASE_TOPIC_SEEDS:
        if pattern.search(text):
            for term in terms:
                key = term.lower()
                if key not in seen:
                    seen.add(key)
                    found.append(term)
    return found


def prepend_leading_case_queries(query: str, queries: list[str]) -> list[str]:
    """Prepend site:indiankanoon.org leading-case queries for matching topics."""
    seeds = leading_case_search_terms(query)
    if not seeds:
        return list(queries)
    prepended: list[str] = []
    seen = {q.lower() for q in queries}
    for term in seeds:
        q = f"site:indiankanoon.org {term}"
        if q.lower() not in seen:
            seen.add(q.lower())
            prepended.append(q)
        if term.lower() not in seen:
            seen.add(term.lower())
            prepended.append(term)
    return prepended + list(queries)
