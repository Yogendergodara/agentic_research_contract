"""Review-lane orchestration: intent LLM + ReviewRouter (Cases 1–4).

Import from here in features:
    from legal_ai_platform.review_orch import ReviewRouter, HttpIntentLLM
    from legal_ai_platform.review_orch.prompts import INTENT_SYSTEM_PROMPT
"""

from legal_ai_platform.review_orch.intent_llm import FixedIntentLLM, HttpIntentLLM, IntentLLM
from legal_ai_platform.review_orch.modes import (
    ERROR_NOT_IMPLEMENTED,
    ERROR_ROUTING_UNAVAILABLE,
    IMPLEMENTED_MODES,
    REVIEW_MODES,
    ReviewMode,
    ReviewModeDecision,
    normalize_review_mode,
)
from legal_ai_platform.review_orch.prompts import INTENT_SYSTEM_PROMPT, build_intent_user_prompt
from legal_ai_platform.review_orch.router import ReviewRouter

__all__ = [
    "ERROR_NOT_IMPLEMENTED",
    "ERROR_ROUTING_UNAVAILABLE",
    "FixedIntentLLM",
    "HttpIntentLLM",
    "IMPLEMENTED_MODES",
    "INTENT_SYSTEM_PROMPT",
    "IntentLLM",
    "REVIEW_MODES",
    "ReviewMode",
    "ReviewModeDecision",
    "ReviewRouter",
    "build_intent_user_prompt",
    "normalize_review_mode",
]
