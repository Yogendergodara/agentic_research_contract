"""Context aggregation: score conversation history, detect follow-ups and references."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field

from legal_ai_platform.intent_classification.reference_terms import REFERENCE_TERMS as _REFERENCE_TERMS
from legal_ai_platform.intent_classification.smalltalk import is_smalltalk as _is_smalltalk

# Legal domain keywords used for topic continuity scoring
_LEGAL_KEYWORDS: frozenset[str] = frozenset(
    {
        "case",
        "court",
        "ipc",
        "bns",
        "bnss",
        "crpc",
        "section",
        "act",
        "law",
        "legal",
        "petition",
        "fir",
        "property",
        "contract",
        "bail",
        "judgment",
        "judgement",
        "dispute",
        "charge",
        "evidence",
        "lawyer",
        "advocate",
        "plaintiff",
        "defendant",
        "appeal",
        "tribunal",
        "civil",
        "criminal",
        "suit",
        "filing",
        "limitation",
        "period",
        "statute",
        "clause",
        "damages",
        "injunction",
        "remedy",
        "relief",
        "writ",
        "notice",
        "affidavit",
        "pleading",
        "hearing",
        "order",
        "decree",
    }
)

_MAX_HISTORY_MESSAGES = int(os.getenv("CONTEXT_MAX_HISTORY_MESSAGES", "10"))
_RELEVANCE_THRESHOLD = 0.15
_SHORT_QUERY_TOKEN_LIMIT = 16
_TOKEN_BUDGET_CHARS = int(os.getenv("CONTEXT_TOKEN_BUDGET_CHARS", "32000"))  # ~8 000 tokens

# Pronouns and contextual references that almost always indicate a follow-up.
# Matched as substrings (not whole-word) against the lowercased query.
_PRONOUN_REFS: frozenset[str] = frozenset(
    {
        " he ", " he's ", " him ", " his ",
        " she ", " she's ", " her ", " hers ",
        " they ", " they're ", " them ", " their ",
        " the employee", " the employer", " the company",
        " the client", " the person", " the worker",
        " this case", " this matter", " this situation",
        " this dispute", " this issue", " this incident",
        " the case", " the matter",
        " our risk", " our risks", " our liability",
        " our position", " our options",
    }
)


@dataclass
class ContextSummary:
    """Processed conversation context ready for downstream use."""

    recent_messages: list[dict[str, str]] = field(default_factory=list)
    current_topic: str = ""
    is_follow_up: bool = False
    detected_references: list[str] = field(default_factory=list)
    relevance_scores: dict[int, float] = field(default_factory=dict)
    # Set when Track A isolation fires — research graph should respect this.
    isolate_turn: bool = False
    prior_user_query: str = ""


class ContextManager:
    """Aggregates conversation history, scores relevance, detects follow-up intent."""

    def process(
        self,
        query: str,
        history: list[dict[str, str]],
        *,
        has_session_contract: bool = False,
    ) -> ContextSummary:
        """
        Score history messages for relevance to the current query, detect
        reference terms, and determine whether the query is a follow-up.

        Args:
            query: Current user query.
            history: List of dicts with 'role' ('user'|'assistant') and 'content'.
            has_session_contract: When True, document-deictic follow-ups keep history.

        Returns:
            ContextSummary with scored history, topic, and follow-up flag.
        """
        if not history:
            return ContextSummary()

        # Track A: self-contained / topic-change / disjoint prior topic must never
        # be treated as follow-ups — that causes the rewriter to inject prior topics.
        try:
            from research_agent.topic_validation import (
                is_document_deictic_followup,
                is_self_contained_new_topic,
                is_topic_change_signal,
                should_isolate_turn,
                topics_are_disjoint,
            )

            prior_user = ""
            for msg in reversed(history or []):
                if msg.get("role") == "user":
                    c = str(msg.get("content") or "").strip()
                    if c and c != (query or "").strip():
                        prior_user = c
                        break

            # Session holds an uploaded contract and the user refers to it —
            # keep history (do not Track-A isolate).
            if has_session_contract and is_document_deictic_followup(query):
                pass  # fall through to normal scoring
            elif (
                is_self_contained_new_topic(query)
                or is_topic_change_signal(query)
                or should_isolate_turn(
                    query,
                    prior_user=prior_user,
                    has_session_contract=has_session_contract,
                )
                or (prior_user and topics_are_disjoint(query, prior_user))
            ):
                return ContextSummary(
                    recent_messages=[],
                    current_topic="",
                    is_follow_up=False,
                    detected_references=[],
                    relevance_scores={},
                    isolate_turn=True,
                    prior_user_query=prior_user,
                )
        except Exception:  # noqa: BLE001
            pass

        detected_refs = self._detect_reference_terms(query)
        scores = self._score_messages(query, history)

        # Keep top-K above threshold, preserving original order
        ordered_scored = sorted(
            [(i, s) for i, s in scores.items() if s >= _RELEVANCE_THRESHOLD],
            key=lambda x: x[1],
            reverse=True,
        )
        top_indices = sorted(
            [i for i, _ in ordered_scored[:_MAX_HISTORY_MESSAGES]]
        )
        recent_messages = [history[i] for i in top_indices]

        # Secondary token-budget guard: drop lowest-scored messages if total
        # content exceeds the character ceiling (prevents runaway context costs
        # even when Java pre-trims to 40 messages / 24 000 chars).
        if sum(len(m.get("content", "")) for m in recent_messages) > _TOKEN_BUDGET_CHARS:
            scored_indices = {i: scores[i] for i in top_indices}
            budget = 0
            kept = []
            for i in sorted(scored_indices, key=scored_indices.__getitem__, reverse=True):
                content = history[i].get("content", "")
                if budget + len(content) > _TOKEN_BUDGET_CHARS:
                    continue
                kept.append(i)
                budget += len(content)
            recent_messages = [history[i] for i in sorted(kept)]

        is_follow_up = self._is_follow_up(query, detected_refs, history)
        if has_session_contract:
            try:
                from research_agent.topic_validation import is_document_deictic_followup

                if is_document_deictic_followup(query):
                    is_follow_up = True
            except Exception:  # noqa: BLE001
                pass
        current_topic = self._extract_topic(history)

        return ContextSummary(
            recent_messages=recent_messages,
            current_topic=current_topic,
            is_follow_up=is_follow_up,
            detected_references=detected_refs,
            relevance_scores=scores,
        )

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _tokenize(self, text: str) -> list[str]:
        return re.findall(r"\b\w+\b", text.lower())

    def _score_messages(
        self,
        query: str,
        history: list[dict[str, str]],
    ) -> dict[int, float]:
        """Score each history message by keyword overlap with the query."""
        query_tokens = set(self._tokenize(query))
        n = len(history)
        scores: dict[int, float] = {}

        for i, msg in enumerate(history):
            content = msg.get("content", "")
            msg_tokens = set(self._tokenize(content))
            if not msg_tokens:
                scores[i] = 0.0
                continue

            overlap = len(query_tokens & msg_tokens)
            base_score = overlap / max(len(query_tokens), len(msg_tokens))

            # Recency boost: more recent messages score higher
            recency_weight = 1.0 + 0.25 * ((i + 1) / n)

            # Legal keyword boost: shared legal terms strengthen relevance
            shared_legal = len((query_tokens | msg_tokens) & _LEGAL_KEYWORDS)
            legal_boost = min(0.2, shared_legal * 0.04)

            scores[i] = min(1.0, base_score * recency_weight + legal_boost)

        return scores

    def _detect_reference_terms(self, query: str) -> list[str]:
        """Find reference terms present in the query."""
        query_lower = query.lower()
        found = []
        for term in _REFERENCE_TERMS:
            # Word/phrase boundary check
            pattern = r"(?<!\w)" + re.escape(term) + r"(?!\w)"
            if re.search(pattern, query_lower):
                found.append(term)
        return found

    def _is_follow_up(
        self,
        query: str,
        detected_refs: list[str],
        history: list[dict[str, str]],
    ) -> bool:
        """Determine if the query is a follow-up to the conversation."""
        if not history:
            return False

        # Greetings and acknowledgments ("ok", "thanks", "ok thankyou") are
        # conversational closers, NOT follow-ups. Marking them as follow-ups
        # would send them to the query rewriter, which reconstructs the prior
        # legal question and re-triggers research the user never asked for.
        if _is_smalltalk(query):
            return False

        # Explicit reference terms always indicate follow-up
        if detected_refs:
            return True

        # Pronoun or contextual reference present → almost always a follow-up
        query_padded = f" {query.lower()} "
        if any(ref in query_padded for ref in _PRONOUN_REFS):
            return True

        # Short queries with no standalone legal topic are likely follow-ups
        tokens = self._tokenize(query)
        if len(tokens) <= _SHORT_QUERY_TOKEN_LIMIT:
            legal_hits = sum(1 for t in tokens if t in _LEGAL_KEYWORDS)
            # If the short query has very few (≤1) legal keywords, it's contextual
            if legal_hits <= 1:
                return True

        return False

    def _extract_topic(self, history: list[dict[str, str]]) -> str:
        """Extract a short topic label from the most recent user message."""
        for msg in reversed(history):
            if msg.get("role") == "user":
                content = msg.get("content", "")
                # Return first 80 chars as a rough topic label
                return content[:80].strip()
        return ""
