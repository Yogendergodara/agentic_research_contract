"""Query rewriting: convert follow-up questions into standalone queries."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from legal_ai_platform.context.context_manager import ContextSummary
from legal_ai_platform.intent_classification.smalltalk import is_smalltalk

if TYPE_CHECKING:
    from legal_ai_platform.intent_classification.llm_client import LlmClient

logger = logging.getLogger(__name__)

_REWRITE_PROMPT = """\
You are a query reformulation assistant for a legal AI system.

The user is in an ongoing conversation. Their latest message is a follow-up that \
references something from the prior conversation. Your job is to rewrite it as a \
fully self-contained, standalone question that captures the user's actual intent.

Conversation so far (most relevant messages):
{context_block}

User's follow-up message: "{query}"

Instructions:
- Return ONLY the rewritten standalone question, nothing else.
- Preserve the user's original intent exactly.
- Resolve pronouns/references ("this", "that", "the case") using the conversation context.
- If the follow-up is already a complete standalone question, return it unchanged.
- Do not add new topics or change the scope of the question.
- Keep it concise (under 30 words ideally).

Standalone question:"""


class QueryRewriter:
    """Rewrites follow-up queries into standalone questions using conversation context."""

    def __init__(self, llm_client: LlmClient | None = None) -> None:
        self._llm = llm_client

    async def rewrite(
        self,
        query: str,
        context_summary: ContextSummary,
    ) -> str:
        """
        Rewrite a follow-up query as a standalone question.

        Returns the original query unchanged if:
        - Not a follow-up
        - Self-contained new topic / topic-change (Track A hard gate)
        - No LLM client available
        - Rewriting fails for any reason
        """
        # Track A: never rewrite self-contained / topic-change / disjoint topics —
        # that is a primary contamination path.
        try:
            from research_agent.topic_validation import (
                is_self_contained_new_topic,
                is_topic_change_signal,
                should_isolate_turn,
                topics_are_disjoint,
            )

            prior_topic = (context_summary.current_topic or "").strip()
            if not prior_topic and context_summary.recent_messages:
                for msg in reversed(context_summary.recent_messages):
                    if msg.get("role") == "user":
                        prior_topic = str(msg.get("content") or "").strip()
                        if prior_topic:
                            break

            if (
                is_self_contained_new_topic(query)
                or is_topic_change_signal(query)
                or should_isolate_turn(query, prior_user=prior_topic)
                or (prior_topic and topics_are_disjoint(query, prior_topic))
            ):
                return query
        except Exception:  # noqa: BLE001
            pass

        if not context_summary.is_follow_up:
            return query

        # Never rewrite greetings/acknowledgments — there is no question to
        # reconstruct, and the LLM would fabricate one from prior context.
        if is_smalltalk(query):
            return query

        if not context_summary.recent_messages:
            return query

        if self._llm is None:
            # Best-effort: prepend topic as context prefix without LLM
            if context_summary.current_topic:
                return f"{query} (regarding: {context_summary.current_topic})"
            return query

        context_block = _build_context_block(context_summary.recent_messages)
        prompt = _REWRITE_PROMPT.format(context_block=context_block, query=query)

        try:
            rewritten = await self._llm.call(prompt, model="summarizer")
            rewritten = rewritten.strip().strip('"').strip("'")

            if rewritten and len(rewritten) > 5:
                logger.debug("query rewritten: %r → %r", query, rewritten)
                return rewritten
        except Exception:
            logger.debug("query rewrite failed, using original", exc_info=True)

        return query


def _build_context_block(messages: list[dict[str, str]]) -> str:
    """Format recent messages into a compact readable block."""
    lines = []
    for msg in messages[-6:]:  # at most 6 turns to keep prompt short
        role = msg.get("role", "unknown").capitalize()
        content = msg.get("content", "").strip()
        if content:
            # Truncate very long messages to keep prompt concise
            if len(content) > 300:
                content = content[:300] + "…"
            lines.append(f"{role}: {content}")
    return "\n".join(lines) if lines else "(no prior context)"
