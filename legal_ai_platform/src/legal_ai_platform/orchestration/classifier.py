"""Task classification for routing queries to the correct agent."""

from __future__ import annotations

import logging
import re
from typing import Any

# task_type "contract" is an alias for the review agent (compliance review).
TASK_TYPE_ALIASES: dict[str, str] = {
    "contract": "review",
    "compliance": "review",
}

logger = logging.getLogger(__name__)


class TaskClassifier:
    """Classify user queries into task types.

    Review routing triggers when:
      - ``task_type`` is review / contract / compliance
      - ``context`` includes contract_document_id + policy_document_ids
      - Query matches review intent patterns

    Structured for future LLM-based classification without changing the orchestrator.
    """

    # Strong review-intent signals: explicit "review/redline this contract"-style
    # phrasing, or compliance-check language. These route to "review" regardless
    # of whether a contract is already attached — if none is, the orchestrator's
    # payload validation asks the user to upload one, which is correct behaviour.
    _STRONG_REVIEW_RULE: re.Pattern[str] = re.compile(
        r"\b("
        r"review\s+(?:this|the|my|our)?\s*(?:contract|agreement|nda|msa|document|clause)"
        r"|(?:contract|agreement|nda|msa)\s+review"
        r"|redline"
        r"|compliance\s+check|check\s+compliance|compare.+policy"
        r"|against\s+(?:our\s+|the\s+)?policy|policy\s+compliance|non[- ]compliant"
        r")\b",
        re.I,
    )

    # Weak signals: bare nouns like "agreement" or "clause" show up constantly in
    # ordinary legal-research questions too (e.g. "stamp duty on a sale agreement",
    # "regulatory requirements for X"). Only treat these as review-intent when a
    # contract is already attached to the request — never from wording alone.
    _WEAK_REVIEW_NOUNS_RULE: re.Pattern[str] = re.compile(
        r"\b(contract|agreement|clause|NDA|MSA|regulatory|regulation)\b", re.I
    )

    _RULES: list[tuple[str, re.Pattern[str]]] = [
        ("review", _STRONG_REVIEW_RULE),
        ("drafting", re.compile(r"\b(draft|write|prepare|generate)\b.*\b(notice|petition|letter|memo)\b", re.I)),
        ("summary", re.compile(r"\b(summarize|summary|summarise)\b", re.I)),
        ("litigation", re.compile(r"\b(litigation|lawsuit|comparable cases|risk)\b", re.I)),
        ("property", re.compile(r"\b(property|real estate|land|lease)\b", re.I)),
        ("ip", re.compile(r"\b(patent|trademark|copyright|intellectual property|IP)\b", re.I)),
        ("translation", re.compile(r"\b(translate|translation)\b", re.I)),
    ]

    DEFAULT_TASK_TYPE = "research"

    def classify(
        self,
        query: str,
        explicit_task_type: str | None = None,
        context: dict[str, Any] | None = None,
    ) -> str:
        """Return the task type for a query."""
        if explicit_task_type:
            return self.normalize_task_type(explicit_task_type)

        ctx = context or {}
        if ctx.get("contract_document_id") and ctx.get("policy_document_ids"):
            return "review"

        has_contract = bool(ctx.get("contract_text") or ctx.get("contract_document_id"))
        if has_contract and self._WEAK_REVIEW_NOUNS_RULE.search(query):
            return "review"

        for task_type, pattern in self._RULES:
            if pattern.search(query):
                logger.info("classifier matched task_type=%s query_len=%d", task_type, len(query))
                return task_type

        logger.info(
            "classifier default task_type=%s query_len=%d",
            self.DEFAULT_TASK_TYPE,
            len(query),
        )
        return self.DEFAULT_TASK_TYPE

    @staticmethod
    def normalize_task_type(task_type: str) -> str:
        """Map legacy aliases (e.g. contract) to registered agent task types."""
        normalized = task_type.strip().lower()
        return TASK_TYPE_ALIASES.get(normalized, normalized)
