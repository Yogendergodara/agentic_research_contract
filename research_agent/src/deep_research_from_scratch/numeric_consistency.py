"""Cross-turn numeric consistency helpers for fee/rate answers."""

from __future__ import annotations

import re

_AMOUNT_RE = re.compile(
    r"(?:"
    r"₹\s*([\d,]+(?:\.\d+)?)\s*(lakh|lac|crore|cr)?|"
    r"\b([\d,]+(?:\.\d+)?)\s*(lakh|lac|crore|cr)\b|"
    r"\bRs\.?\s*([\d,]+(?:\.\d+)?)\s*(lakh|lac|crore|cr)?"
    r")",
    re.IGNORECASE,
)
_PERCENT_RE = re.compile(
    r"(\d+(?:\.\d+)?)\s*%|"
    r"(\d+(?:\.\d+)?)\s*(?:per\s*cent|percent)\b",
    re.IGNORECASE,
)

_UNCERTAINTY_NOTE = (
    "\n\n*Note: An earlier answer in this session stated a different figure for a "
    "substantially similar question. Treat both amounts as unverified until confirmed "
    "against a retrieved fee schedule or notification URL.*"
)


def _norm_amount(num: str, unit: str | None) -> str:
    raw = (num or "").replace(",", "")
    try:
        value = float(raw)
    except ValueError:
        return f"{num}|{unit or ''}".lower()
    u = (unit or "").lower()
    if u in {"lakh", "lac"}:
        value *= 100_000
    elif u in {"crore", "cr"}:
        value *= 10_000_000
    # Round to avoid 10000.0 vs 10000 noise
    if abs(value - round(value)) < 1e-6:
        return str(int(round(value)))
    return f"{value:.2f}"


def extract_numeric_figures(text: str) -> set[str]:
    """Extract normalized amount and percent figures from answer text."""
    found: set[str] = set()
    for m in _AMOUNT_RE.finditer(text or ""):
        if m.group(1) is not None:
            found.add(_norm_amount(m.group(1), m.group(2)))
        elif m.group(3) is not None:
            found.add(_norm_amount(m.group(3), m.group(4)))
        elif m.group(5) is not None:
            found.add(_norm_amount(m.group(5), m.group(6)))
    for m in _PERCENT_RE.finditer(text or ""):
        pct = m.group(1) or m.group(2)
        if pct:
            found.add(f"{pct}%")
    return found


def queries_are_near_repeat(current: str, prior: str, *, threshold: float = 0.45) -> bool:
    """Cheap token Jaccard — True when the user re-asked a substantially similar question."""
    def tokens(s: str) -> set[str]:
        stop = {
            "the", "and", "for", "with", "what", "is", "are", "a", "an", "of", "to",
            "in", "on", "under", "india", "please", "tell", "me",
        }
        return {
            t.lower()
            for t in re.findall(r"[A-Za-z0-9][A-Za-z0-9\-]{1,}", s or "")
            if t.lower() not in stop
        }

    a, b = tokens(current), tokens(prior)
    if not a or not b:
        return False
    return len(a & b) / max(1, len(a | b)) >= threshold


def detect_cross_turn_numeric_contradictions(
    prior_assistant: str,
    new_answer: str,
) -> bool:
    """True when prior and new answers assert different amounts/percents."""
    prior_figs = extract_numeric_figures(prior_assistant)
    new_figs = extract_numeric_figures(new_answer)
    if not prior_figs or not new_figs:
        return False
    # Contradiction when sets differ and share no common figure
    if prior_figs == new_figs:
        return False
    if prior_figs & new_figs:
        # Shared some figures; still contradict if both have exclusive amounts
        return bool((prior_figs - new_figs) and (new_figs - prior_figs))
    return True


def answer_has_schedule_citation(answer: str) -> bool:
    """True when the answer appears to cite a retrieved schedule/notification URL."""
    text = (answer or "").lower()
    if re.search(r"https?://\S*(indiacode|egazette|delhihighcourt|rera|gov\.in)", text):
        return True
    if re.search(r"\[(?:india code|web|indian kanoon):\d+\]", text, re.IGNORECASE):
        return True
    return False


def annotate_numeric_uncertainty_if_needed(
    *,
    current_query: str,
    prior_query: str,
    prior_assistant: str,
    new_answer: str,
) -> str:
    """Append uncertainty note when a near-repeat question flips unsourced figures."""
    if not new_answer or not prior_assistant:
        return new_answer
    if not queries_are_near_repeat(current_query, prior_query):
        return new_answer
    if not detect_cross_turn_numeric_contradictions(prior_assistant, new_answer):
        return new_answer
    if answer_has_schedule_citation(new_answer):
        return new_answer
    if "earlier answer in this session stated a different figure" in new_answer.lower():
        return new_answer
    return new_answer.rstrip() + _UNCERTAINTY_NOTE
