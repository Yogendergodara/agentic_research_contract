"""Myth / overgeneralization structure validation (fail-closed)."""

from __future__ import annotations

import logging
import re

from deep_research_from_scratch.brief_isolation import query_needs_myth_correction

logger = logging.getLogger(__name__)

_TRUE_MARKERS = re.compile(
    r"\b("
    r"what\s+is\s+true|the\s+accurate\s+(?:core\s+)?rule|correct(?:ly)?\s+stated|"
    r"partial(?:ly)?\s+correct|true\s+in\s+part|it\s+is\s+correct\s+that|"
    r"under\s+(?:the\s+)?(?:act|law|contract)|may\s+be\s+(?:enforceable|valid)"
    r")\b",
    re.IGNORECASE,
)
_LIMIT_MARKERS = re.compile(
    r"\b("
    r"limiting\s+conditions?|however|except(?:ion|ions)?|subject\s+to|"
    r"depending\s+on|only\s+(?:when|if|where|for)|provided\s+that|"
    r"does\s+not\s+(?:always|apply\s+to\s+all)|not\s+(?:always|universal)"
    r")\b",
    re.IGNORECASE,
)
_OVERBREADTH_MARKERS = re.compile(
    r"\b("
    r"what\s+is\s+false|false\s+as\s+a\s+universal|overgeneraliz|"
    r"not\s+(?:always|universally|absolutely)|myth|"
    r"does\s+not\s+(?:mean|follow)|cannot\s+be\s+said\s+that|"
    r"it\s+is\s+(?:incorrect|wrong)\s+to\s+(?:say|claim)|"
    r"no\s+(?:blanket|absolute|universal)"
    r")\b",
    re.IGNORECASE,
)


def validate_myth_structure(query: str, response: str) -> bool:
    """Require a scoped correction when the query signals a myth/overgeneralization."""
    if not query_needs_myth_correction(query):
        return True
    text = response or ""
    if not text.strip():
        return False
    has_true = bool(_TRUE_MARKERS.search(text))
    has_limit = bool(_LIMIT_MARKERS.search(text))
    has_over = bool(_OVERBREADTH_MARKERS.search(text))
    # Flat denial without scoping fails; need at least limit + (true or overbreadth)
    if has_limit and (has_true or has_over):
        return True
    if has_true and has_limit and has_over:
        return True
    logger.critical(
        "MYTH_STRUCTURE_FAIL: query needs scoped correction but response lacks "
        "true/limit/overbreadth markers (true=%s limit=%s over=%s)",
        has_true,
        has_limit,
        has_over,
    )
    return False
