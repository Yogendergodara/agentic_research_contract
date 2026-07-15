"""Research brief topic isolation — prevent prior-session topic contamination."""

from __future__ import annotations

import re

from langchain_core.messages import AIMessage

from deep_research_from_scratch.topic_validation import (
    extract_topic_lock,
    is_self_contained_new_topic,
    is_topic_change_signal,
)


def extract_prior_topics(messages: list) -> list[str]:
    """Extract a short topic hint from the immediately prior assistant message."""
    for msg in reversed(messages):
        if isinstance(msg, AIMessage) and isinstance(msg.content, str):
            content = msg.content.strip()
            if content:
                words = content.split()[:50]
                return [" ".join(words)[:100]]
    return []


def is_follow_up_brief(brief: str) -> bool:
    """True when the brief is a continuation of the prior topic."""
    upper = (brief or "").upper()
    return (
        "TURN_TYPE: FOLLOW_UP" in upper
        or "TURN_TYPE: REFORMAT" in upper
        or "TURN_TYPE: PERSONA_SWITCH" in upper
        or "USER ACCEPTED THE OFFER:" in upper
    )


def append_topic_isolation_to_brief(
    brief: str,
    messages: list,
    *,
    isolate_turn: bool = False,
    query: str = "",
) -> str:
    """Deterministically add TOPIC_ISOLATION / TOPIC_LOCK for new-topic turns.

    When ``isolate_turn`` is True (reset_pending consumed, or self-contained
    new topic), do NOT inject prior-topic text into the brief at all — only
    a hard PRIOR_CONTEXT: none + TOPIC_LOCK line.
    """
    if is_follow_up_brief(brief) and not isolate_turn:
        return brief

    text = brief or ""
    lock = extract_topic_lock(query) if query else ""

    if isolate_turn or is_self_contained_new_topic(query) or is_topic_change_signal(query):
        if "TOPIC_LOCK:" not in text.upper() and lock:
            text = text.rstrip() + f"\nTOPIC_LOCK: {lock}"
        if "PRIOR_CONTEXT:" not in text.upper():
            text = text.rstrip() + "\nPRIOR_CONTEXT: none"
        if "TOPIC_ISOLATION:" not in text.upper():
            text = (
                text.rstrip()
                + "\nTOPIC_ISOLATION: Ignore all prior conversation topics. "
                "Answer ONLY the current TOPIC_LOCK / ANSWERING line."
            )
        return text

    if "TOPIC_ISOLATION:" in text:
        return text

    prior_topics = extract_prior_topics(messages)
    if not prior_topics:
        return text

    isolation = (
        f"\nTOPIC_ISOLATION: Do not reference these prior topics in the response: "
        f"{', '.join(prior_topics)}. Answer ONLY the current question."
    )
    return text.rstrip() + isolation


_VALID_PERSONAS = frozenset({"judge", "lawyer", "layperson", "law_student", "regulator"})


def append_persona_to_brief(brief: str, persona: str) -> str:
    """Append PERSONA REQUESTED when not already present."""
    if not persona or persona.lower() not in _VALID_PERSONAS:
        return brief
    if "PERSONA REQUESTED:" in (brief or "").upper():
        return brief
    return brief.rstrip() + f"\nPERSONA REQUESTED: {persona.lower()}"


_MYTH_SIGNAL_RE = re.compile(
    r"\b("
    r"always|never|myth|is\s+it\s+true\s+that|can\s+they\s+really|"
    r"is\s+it\s+correct\s+that|people\s+say|commonly\s+believed|"
    r"at\s+will|no\s+contract\s+needed|verbal\s+contracts?\s+are\s+not"
    r")\b",
    re.IGNORECASE,
)


def query_needs_myth_correction(query: str) -> bool:
    """True when the user query signals a myth or overgeneralized legal assertion."""
    return bool(_MYTH_SIGNAL_RE.search(query or ""))


def append_myth_correction_to_brief(brief: str, query: str) -> str:
    """Inject myth-correction instruction when the query looks like an overgeneralization."""
    if not query_needs_myth_correction(query):
        return brief
    if "MYTH / OVERGENERALIZATION" in (brief or "").upper() or "MYTH_CORRECTION:" in (brief or "").upper():
        return brief
    from deep_research_from_scratch.prompts import MYTH_CORRECTION_BLOCK

    return (brief or "").rstrip() + "\nMYTH_CORRECTION: apply\n" + MYTH_CORRECTION_BLOCK.strip()
