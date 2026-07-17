"""Review case modes for the review-lane router."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

ReviewMode = Literal[
    "contract_qa",
    "policy_compare",
    "scoped_check",
    "adhoc_test",
]

REVIEW_MODES: frozenset[str] = frozenset(
    {"contract_qa", "policy_compare", "scoped_check", "adhoc_test"}
)

# Cases 1–4 live when agents are wired in the container.
IMPLEMENTED_MODES: frozenset[str] = frozenset(
    {"contract_qa", "policy_compare", "scoped_check", "adhoc_test"}
)

ERROR_NOT_IMPLEMENTED = "REVIEW_MODE_NOT_IMPLEMENTED"
ERROR_ROUTING_UNAVAILABLE = "ROUTING_UNAVAILABLE"

INTENT_FAIL_REASONS = frozenset(
    {
        "rate_limit",
        "timeout",
        "http_error",
        "missing_api_key",
        "unparseable_llm_json",
        "invalid_mode",
        "llm_error",
    }
)


@dataclass(frozen=True)
class ReviewModeDecision:
    """Result of intent selection for the review lane."""

    mode: ReviewMode
    confidence: float
    reason: str
    intent_source: Literal["explicit", "llm", "fallback", "unavailable"]
    rationale: str = ""
    signals: dict[str, Any] = field(default_factory=dict)
    routing_unavailable: bool = False
    intent_fail_reason: str | None = None
    llm_retry_count: int = 0


def normalize_review_mode(value: str | None) -> ReviewMode | None:
    """Return a valid ReviewMode or None."""
    if not value:
        return None
    cleaned = str(value).strip().lower()
    if cleaned in REVIEW_MODES:
        return cleaned  # type: ignore[return-value]
    return None
