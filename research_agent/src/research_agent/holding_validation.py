"""Case holding verification — catch real case names with wrong year/holding."""

from __future__ import annotations

import logging
import re

logger = logging.getLogger(__name__)

# Known inverted / fabricated holdings attached to real case names.
_KNOWN_HOLDING_ERRORS: list[tuple[re.Pattern[str], re.Pattern[str], str]] = [
    # (case name pattern, wrong-holding pattern, note)
    (
        re.compile(r"\bbalco\b", re.IGNORECASE),
        re.compile(r"\(2022\)\s*14\s*scc\s*688|separabilit", re.IGNORECASE),
        "BALCO is (2012) 9 SCC 552 — seat-centric territoriality; not a 2022 separability holding",
    ),
    (
        re.compile(r"\bbhatia\s+international\b", re.IGNORECASE),
        re.compile(r"\(2017\)\s*15\s*scc\s*618", re.IGNORECASE),
        "Bhatia International is (2002) 4 SCC 105 — wrong year/citation",
    ),
    (
        re.compile(r"\bm\.?\s*c\.?\s*mehta\b", re.IGNORECASE),
        re.compile(
            r"director\s+vicarious\s+liabilit|vicarious\s+liabilit\w*\s+of\s+directors",
            re.IGNORECASE,
        ),
        "M.C. Mehta is environmental PIL jurisprudence — not director vicarious liability",
    ),
    (
        re.compile(r"\bpraful\s+b\.?\s*desai\b", re.IGNORECASE),
        re.compile(
            r"\b(prohibit|prohibited|cannot|not\s+permitted|barred).{0,40}"
            r"(video\s*-?\s*conferenc|remote\s+evidence|virtual\s+hearing)|"
            r"(video\s*-?\s*conferenc|remote\s+evidence).{0,40}"
            r"\b(prohibit|prohibited|cannot|not\s+permitted|barred)\b",
            re.IGNORECASE | re.DOTALL,
        ),
        "Praful B. Desai permits video-conferencing evidence — do not invert the holding",
    ),
]

_SELF_CONTRADICTION_GUARANTEE = re.compile(
    r"(guarantee\s+survives|survival\s+of\s+(?:the\s+)?guarantee).{0,200}"
    r"(does\s+not\s+automatically\s+survive|does\s+not\s+survive)|"
    r"(does\s+not\s+automatically\s+survive|does\s+not\s+survive).{0,200}"
    r"(guarantee\s+survives|survival\s+of\s+(?:the\s+)?guarantee)",
    re.IGNORECASE | re.DOTALL,
)


def holdings_are_consistent(query: str, response: str) -> bool:
    """Return False when known inverted/wrong holdings or self-contradictions appear."""
    text = response or ""
    if not text.strip():
        return True

    for case_re, wrong_re, note in _KNOWN_HOLDING_ERRORS:
        if case_re.search(text) and wrong_re.search(text):
            # Allow answers that actively correct the error
            if re.search(
                r"\b(incorrect|wrong|miscite|not\s+\(?2022|actually\s+\(?2012|"
                r"permits?\s+video|does\s+not\s+prohibit)\b",
                text,
                re.IGNORECASE,
            ):
                continue
            logger.critical("HOLDING_ERROR: %s", note)
            return False

    # Only enforce guarantee self-contradiction on guarantor/IBC queries
    q = (query or "").lower()
    if any(t in q for t in ("guarantor", "guarantee", "moratorium", "ibc")):
        if _SELF_CONTRADICTION_GUARANTEE.search(text):
            logger.critical(
                "HOLDING_SELF_CONTRADICTION: guarantee survival stated both ways"
            )
            return False

    return True


def scrub_known_holding_errors(response: str) -> str:
    """Annotate known wrong holdings inline when they slip past the writer."""
    text = response or ""
    for case_re, wrong_re, note in _KNOWN_HOLDING_ERRORS:
        if case_re.search(text) and wrong_re.search(text):
            text = text.rstrip() + (
                f"\n\n*[Holding verification: {note}. Verify the cited year/ratio "
                "against the retrieved judgment text before relying on it.]*"
            )
            break
    return text
