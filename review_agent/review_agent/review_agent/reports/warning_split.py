"""Split report warnings into counsel-facing vs operator telemetry (Phase A).

Render-time only — does not mutate `report.warnings` / API payload.
"""

from __future__ import annotations

_PREFIXES = ("config_advisory:", "runtime:")

_SUBSTRINGS = (
    "classifier note",
    "classifier fallback",
    "ingested contract from contract_text",
    "contract will be ingested from contract_text before review",
    "obligation dedupe removed",
    "obligation compare omitted",
    "obligation compare returned >",
    "deduped ",
    "arbitrated ",
    "post-gap arbitrate",
    "post-grounding arbitrate",
    "final gap verify",
    "marked unclear for final verify",
    "routed to gap verify",
    "unclear finding(s)",
    "not eligible for re-compare",
    "promoted to compare_omitted",
    "off-topic policy hit",
    "policy coverage gate",
    "topic mismatch guard downgraded",
    "section coverage",
    "coverage backfill",
    "had no retrieved policy context",
    "outside candidate fence",
    "dropped ",
)

_COUNSEL_FORCE_KEEP_SUBSTRINGS = (
    "finding ungrounded",
    "grounding failed",
    "obligation extract LLM failed",
    "REVIEW INCOMPLETE",
)

_COUNSEL_HIGHLIGHTS_UNAVAILABLE_PREFIX = "counsel_highlights unavailable:"
_COUNSEL_HIGHLIGHTS_COUNSEL_LINE = "Worth seeing unavailable (see Operator notes)."


def split_counsel_and_ops_warnings(warnings: list[str]) -> tuple[list[str], list[str]]:
    """Return (counsel_warnings, operator_notes). Force-keep wins over demote."""
    counsel: list[str] = []
    ops: list[str] = []
    highlights_counsel_emitted = False

    for warning in warnings:
        text = str(warning)
        if any(keep in text for keep in _COUNSEL_FORCE_KEEP_SUBSTRINGS):
            counsel.append(text)
            continue

        if text.startswith(_COUNSEL_HIGHLIGHTS_UNAVAILABLE_PREFIX) or (
            _COUNSEL_HIGHLIGHTS_UNAVAILABLE_PREFIX in text
        ):
            ops.append(text)
            if not highlights_counsel_emitted:
                counsel.append(_COUNSEL_HIGHLIGHTS_COUNSEL_LINE)
                highlights_counsel_emitted = True
            continue

        if text.startswith(_PREFIXES) or any(needle in text for needle in _SUBSTRINGS):
            ops.append(text)
        else:
            counsel.append(text)

    return counsel, ops
