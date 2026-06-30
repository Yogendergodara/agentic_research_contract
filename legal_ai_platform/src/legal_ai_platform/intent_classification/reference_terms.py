"""Shared follow-up / reference-term vocabulary.

Both the intent classifier and the context manager must agree on which words
signal that a query refers back to the prior turn. Keeping a single source of
truth here prevents the two lists from drifting apart silently.
"""

from __future__ import annotations

REFERENCE_TERMS: frozenset[str] = frozenset(
    {
        # Demonstratives / anaphora
        "this",
        "that",
        "it",
        "the above",
        "the previous",
        "same",
        # Continuations
        "continue",
        "proceed",
        "go ahead",
        "improve this",
        "elaborate",
        "expand",
        # Additive follow-ups
        "what else",
        "also tell",
        "and also",
        "additionally",
        "more about",
        "tell me more",
        "explain more",
        # Referencing prior content
        "same case",
        "same issue",
        "that case",
        "that issue",
        "previous output",
        "previous answer",
    }
)
