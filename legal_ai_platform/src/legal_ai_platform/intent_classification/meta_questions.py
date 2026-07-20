"""Detect questions about the assistant itself (its routing/process/model),
as opposed to substantive legal questions — routed to a direct LLM reply
rather than the research/review/summary agents.
"""

from __future__ import annotations

import re

_META_SELF_REF_RE = re.compile(
    r"\b(you|your|yourself|nyaya|this\s+(ai|assistant|bot|chatbot|system|platform|tool)|the\s+assistant)\b",
    re.IGNORECASE,
)

# Deliberately excludes a bare "how do you" — that would swallow common,
# legitimate legal phrasings like "how do you calculate penalty for theft"
# or "how do you file for divorce". Only meta-process verbs qualify.
_META_MECHANISM_RE = re.compile(
    r"\b(rout\w*|classif\w*|decid\w*|knowledge\s*base|"
    r"how\s+(do|does|would|did)\s+"
    r"(you|this\s+(ai|assistant|bot|chatbot|system|platform|tool)|it|nyaya)\s+"
    r"(route|process|decide|classify|choose|determine|work|handle)|"
    r"which\s+agent|what\s+agent|which\s+(llm|model)|what\s+model|"
    r"built|trained|training\s+data|architect\w*|pipelin\w*|algorithm\w*|"
    r"source\s+code|system\s+prompt|internal\s+(instructions?|logic|prompts?)|"
    r"under\s+the\s+hood|(who|what)\s+are\s+you|what\s+(can|do)\s+you\s+do)\b",
    re.IGNORECASE,
)


def is_meta_question(query: str) -> bool:
    """True when the query asks about the assistant's own process/identity/model."""
    if not query:
        return False
    return bool(_META_SELF_REF_RE.search(query) and _META_MECHANISM_RE.search(query))
