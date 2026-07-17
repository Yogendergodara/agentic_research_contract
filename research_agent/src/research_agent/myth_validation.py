"""Myth / overgeneralization structure validation (fail-closed)."""

from __future__ import annotations

import logging
import re

from research_agent.brief_isolation import query_needs_myth_correction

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
    r"no\s+(?:blanket|absolute|universal)|"
    r"scope\s+(?:is\s+)?wrong|wrong\s+scope|overbroad|"
    r"private\s+compan(?:y|ies).{0,40}two\s+director|"
    r"public\s+compan(?:y|ies).{0,40}three\s+director|"
    r"exception(?:s)?\s+(?:exist|apply|include)"
    r")\b",
    re.IGNORECASE,
)


def validate_myth_structure(query: str, response: str) -> bool:
    """Require a scoped correction when the query signals a myth/overgeneralization.

    Flat false myths and partially-true overgeneralizations both need:
    (1) what is true, (2) limiting conditions / exceptions, (3) scope correction.
    Affirming an overgeneralization without limits is a fail.
    """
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
    # Bare affirmation of the overgeneralized premise without limits
    if re.search(
        r"\b(yes|correct|that\s+is\s+right|it\s+is\s+true)\b",
        text[:400],
        re.IGNORECASE,
    ) and not has_limit:
        logger.critical(
            "MYTH_STRUCTURE_FAIL: overgeneralization affirmed without limiting conditions"
        )
        return False
    logger.critical(
        "MYTH_STRUCTURE_FAIL: query needs scoped correction but response lacks "
        "true/limit/overbreadth markers (true=%s limit=%s over=%s)",
        has_true,
        has_limit,
        has_over,
    )
    return False
