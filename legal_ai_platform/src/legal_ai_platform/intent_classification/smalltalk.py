"""Shared small-talk / acknowledgment detection.

Used by the intent classifier (to short-circuit to a conversational reply),
the context manager (acknowledgments are NOT follow-ups and must never be
rewritten into legal questions), and the routing engine (to keep prior legal
context out of greeting replies).
"""

from __future__ import annotations

import re

# Whole-message phrases that are small talk. Matched after normalization
# (lowercase, punctuation stripped, whitespace collapsed).
SMALLTALK_PHRASES = frozenset(
    {
        "hi",
        "hii",
        "hiya",
        "hey",
        "heya",
        "hello",
        "helo",
        "yo",
        "hola",
        "namaste",
        "namaskar",
        "good morning",
        "good afternoon",
        "good evening",
        "good day",
        "good night",
        "greetings",
        "thanks",
        "thank you",
        "thank u",
        "thankyou",
        "thx",
        "ty",
        "ok",
        "okay",
        "k",
        "cool",
        "great",
        "nice",
        "bye",
        "goodbye",
        "see you",
        "how are you",
        "how are you doing",
        "whats up",
        "what's up",
        "sup",
        "who are you",
        "what are you",
        "what can you do",
        "what do you do",
        "help",
        "help me",
        "test",
        "testing",
    }
)

# Acknowledgment words — a short message made ENTIRELY of these (plus fillers)
# is small talk even when the exact combination isn't in SMALLTALK_PHRASES
# (e.g. "ok thankyou", "thanks a lot", "great thank you so much").
# Deliberately excludes yes/no — those can be real answers to a clarification.
_ACK_TOKENS = frozenset(
    {
        "ok", "okay", "okk", "kk", "k", "fine", "good", "great", "nice", "cool",
        "perfect", "awesome", "excellent", "wonderful", "super", "sure",
        "alright", "right", "done", "noted", "understood", "got", "gotcha",
        "clear", "helpful", "welcome", "thanks", "thank", "thankyou", "thx",
        "ty", "tysm", "appreciate", "appreciated", "bye", "goodbye", "tata",
        "hmm", "hm", "oh", "ohh", "wow", "acha", "accha", "theek", "thik",
        "hello", "hi", "hey", "namaste",
    }
)

# Neutral filler words allowed alongside acknowledgment tokens.
_FILLER_TOKENS = frozenset(
    {
        "a", "lot", "lots", "so", "much", "very", "you", "u", "ya", "that",
        "it", "its", "is", "was", "for", "really", "the", "this", "of", "my",
        "me", "and", "too", "then", "now", "sir", "maam", "ji", "bhai", "bro",
        "dear", "buddy", "man", "dude",
    }
)

_MAX_ACK_TOKENS = 6


def _normalize(query: str) -> str:
    normalized = re.sub(r"[^\w\s]", " ", query.lower())
    return re.sub(r"\s+", " ", normalized).strip()


def _collapse_elongation(token: str) -> str:
    """Collapse repeated letters: 'hiii' → 'hi', 'okkk' → 'ok'."""
    return re.sub(r"(.)\1+", r"\1", token)


def is_smalltalk(query: str) -> bool:
    """True when the ENTIRE message is a greeting, thanks, or acknowledgment.

    A real legal question that merely opens with "hi" or "ok" is never
    suppressed — every token must be small talk for this to return True.
    """
    if not query:
        return False
    normalized = _normalize(query)
    if not normalized:
        return False

    if normalized in SMALLTALK_PHRASES:
        return True

    # Elongated single-word greetings: "hiii", "heyyy", "okkk"
    if " " not in normalized and _collapse_elongation(normalized) in SMALLTALK_PHRASES:
        return True

    # Compositional acknowledgments: short messages made only of ack + filler
    # tokens, with at least one genuine ack token ("ok thankyou", "thanks a lot").
    tokens = normalized.split()
    if len(tokens) <= _MAX_ACK_TOKENS:
        has_ack = False
        for token in tokens:
            collapsed = _collapse_elongation(token)
            if token in _ACK_TOKENS or collapsed in _ACK_TOKENS:
                has_ack = True
            elif token not in _FILLER_TOKENS:
                return False
        return has_ack

    return False


def smalltalk_direct_reply(query: str) -> str | None:
    """Return an instant canned reply for pure small talk, or None if not applicable."""
    if not is_smalltalk(query):
        return None
    normalized = _normalize(query)
    if not normalized:
        return None

    thanks_tokens = {
        "thanks", "thank", "thankyou", "thx", "ty", "tysm", "appreciate", "appreciated",
    }
    tokens = normalized.split()
    if any(t in thanks_tokens or _collapse_elongation(t) in thanks_tokens for t in tokens):
        return (
            "You're welcome! If you have another legal question on Indian law, "
            "I'm here to help."
        )

    if normalized in {"bye", "goodbye", "see you", "good night", "tata"}:
        return "Goodbye! Feel free to come back anytime you need legal research help."

    if normalized in {"who are you", "what are you", "what can you do", "what do you do", "help", "help me"}:
        return (
            "I'm Nyaya AI — a legal research assistant focused on Indian law. "
            "Ask me about statutes, case law, contracts, compliance, or upload a document for review."
        )

    return (
        "Hello! I'm Nyaya AI, your legal research assistant for Indian law. "
        "How can I help you today?"
    )
