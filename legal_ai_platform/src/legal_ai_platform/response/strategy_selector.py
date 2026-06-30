"""Response strategy selection: maps intent + context → adaptive format config."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from legal_ai_platform.context.context_manager import ContextSummary
    from legal_ai_platform.intent_classification.intent_classifier import IntentResult
    from legal_ai_platform.intent_classification.enums import UserIntent


class ResponseStrategy(str, Enum):
    """Response format strategies."""

    CONVERSATIONAL = "conversational"
    INFORMATIONAL = "informational"
    RESEARCH = "research"
    PLANNING = "planning"
    COMPARISON = "comparison"
    DRAFTING = "drafting"
    TECHNICAL = "technical"


@dataclass
class ResponseConfig:
    """Configuration for adaptive response generation."""

    strategy: ResponseStrategy
    max_length: Literal["short", "medium", "long"]
    tone: Literal["conversational", "formal", "analytical"]
    required_sections: list[str] = field(default_factory=list)
    skip_sections: list[str] = field(default_factory=list)


# Intent name → default strategy mapping (override by context below)
_INTENT_STRATEGY_MAP: dict[str, ResponseStrategy] = {
    # Direct LLM intents — informational unless follow-up
    "GENERAL_LEGAL_INFO": ResponseStrategy.INFORMATIONAL,
    "DEFINITION_LOOKUP": ResponseStrategy.INFORMATIONAL,
    "LEGAL_CONCEPT": ResponseStrategy.INFORMATIONAL,
    "FAQ": ResponseStrategy.INFORMATIONAL,
    # Research intents — full research format
    "LEGAL_RESEARCH": ResponseStrategy.RESEARCH,
    "CASE_LAW_SEARCH": ResponseStrategy.RESEARCH,
    "STATUTE_INTERPRETATION": ResponseStrategy.RESEARCH,
    "PRECEDENT_SEARCH": ResponseStrategy.RESEARCH,
    # Contract intents — comparison/analytical
    "CONTRACT_REVIEW": ResponseStrategy.COMPARISON,
    "CONTRACT_ANALYSIS": ResponseStrategy.COMPARISON,
    "CONTRACT_COMPARISON": ResponseStrategy.COMPARISON,
    "CLAUSE_EXTRACTION": ResponseStrategy.COMPARISON,
    # Litigation / case prep — planning format
    "CASE_PREPARATION": ResponseStrategy.PLANNING,
    "ARGUMENT_BUILDING": ResponseStrategy.PLANNING,
    "EVIDENCE_ANALYSIS": ResponseStrategy.PLANNING,
    "STRATEGY_DEVELOPMENT": ResponseStrategy.PLANNING,
    "WITNESS_PREP": ResponseStrategy.PLANNING,
    # Drafting intents
    "PLEADING_DRAFT": ResponseStrategy.DRAFTING,
    "MEMO_DRAFT": ResponseStrategy.DRAFTING,
    "LETTER_DRAFT": ResponseStrategy.DRAFTING,
    # Other
    "DOC_PARSING": ResponseStrategy.TECHNICAL,
    "DOC_SUMMARIZATION": ResponseStrategy.INFORMATIONAL,
    "DOC_TRANSLATION": ResponseStrategy.TECHNICAL,
    "CONFLICT_CHECK": ResponseStrategy.INFORMATIONAL,
    # Fallbacks
    "UNCLEAR": ResponseStrategy.CONVERSATIONAL,
    "OUT_OF_SCOPE": ResponseStrategy.CONVERSATIONAL,
}

_STRATEGY_CONFIGS: dict[ResponseStrategy, ResponseConfig] = {
    ResponseStrategy.CONVERSATIONAL: ResponseConfig(
        strategy=ResponseStrategy.CONVERSATIONAL,
        max_length="short",
        tone="conversational",
        required_sections=["direct_reply", "next_steps"],
        skip_sections=["key_authorities", "jurisdiction_header", "topic_snapshot", "key_points", "analysis"],
    ),
    ResponseStrategy.INFORMATIONAL: ResponseConfig(
        strategy=ResponseStrategy.INFORMATIONAL,
        max_length="medium",
        tone="formal",
        required_sections=["direct_answer", "key_points"],
        skip_sections=["key_authorities"],
    ),
    ResponseStrategy.RESEARCH: ResponseConfig(
        strategy=ResponseStrategy.RESEARCH,
        max_length="long",
        tone="analytical",
        required_sections=["jurisdiction_header", "topic_snapshot", "direct_answer", "key_authorities", "key_points", "analysis", "next_steps"],
        skip_sections=[],
    ),
    ResponseStrategy.PLANNING: ResponseConfig(
        strategy=ResponseStrategy.PLANNING,
        max_length="medium",
        tone="formal",
        required_sections=["direct_answer", "checklist", "next_steps"],
        skip_sections=["key_authorities", "analysis"],
    ),
    ResponseStrategy.COMPARISON: ResponseConfig(
        strategy=ResponseStrategy.COMPARISON,
        max_length="long",
        tone="analytical",
        required_sections=["direct_answer", "key_points", "analysis", "next_steps"],
        skip_sections=[],
    ),
    ResponseStrategy.DRAFTING: ResponseConfig(
        strategy=ResponseStrategy.DRAFTING,
        max_length="long",
        tone="formal",
        required_sections=["direct_answer", "draft_content", "next_steps"],
        skip_sections=[],
    ),
    ResponseStrategy.TECHNICAL: ResponseConfig(
        strategy=ResponseStrategy.TECHNICAL,
        max_length="medium",
        tone="analytical",
        required_sections=["direct_answer", "key_points", "next_steps"],
        skip_sections=[],
    ),
}


class ResponseStrategySelector:
    """Selects the appropriate response format based on intent and context."""

    def select(
        self,
        intent_result: IntentResult,
        query: str,
        context_summary: ContextSummary,
    ) -> ResponseConfig:
        """
        Choose a ResponseConfig based on:
        1. Whether this is a follow-up (context_summary.is_follow_up)
        2. The detected intent
        3. Query characteristics (length, topic)
        """
        intent_name = intent_result.primary_intent.name

        # Follow-up with a short query → conversational regardless of intent
        if context_summary.is_follow_up and _is_short_query(query):
            # Exception: planning intents in a follow-up should keep planning format
            if intent_name in ("CASE_PREPARATION", "STRATEGY_DEVELOPMENT", "ARGUMENT_BUILDING"):
                return _STRATEGY_CONFIGS[ResponseStrategy.PLANNING]
            return _STRATEGY_CONFIGS[ResponseStrategy.CONVERSATIONAL]

        strategy = _INTENT_STRATEGY_MAP.get(intent_name, ResponseStrategy.RESEARCH)
        return _STRATEGY_CONFIGS[strategy]


def _is_short_query(query: str) -> bool:
    words = query.split()
    return len(words) <= 15
