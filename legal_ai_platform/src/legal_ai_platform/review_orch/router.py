"""Review lane router — sits on registry key ``review``.

Main orch keeps calling ``registry.get("review").execute(request)``.
Mode selection is **LLM-first** (dynamic). Hard rules are only thin
production safety nets for unambiguous structural cases.
"""

from __future__ import annotations

import logging
import re
from typing import Any

from legal_ai_platform.agents.base.base_agent import BaseAgent
from legal_ai_platform.models.agent import AgentRequest, AgentResponse
from legal_ai_platform.models.policy_resolve import has_pasted_policy_text, resolve_pasted_policies
from legal_ai_platform.observability.hooks import HookRegistry
from legal_ai_platform.review_orch.intent_llm import FixedIntentLLM, IntentLLM
from legal_ai_platform.review_orch.modes import (
    ERROR_NOT_IMPLEMENTED,
    ERROR_ROUTING_UNAVAILABLE,
    IMPLEMENTED_MODES,
    ReviewMode,
    ReviewModeDecision,
    normalize_review_mode,
)
from legal_ai_platform.review_orch.response_envelope import apply_response_envelope

logger = logging.getLogger(__name__)

_FULL_POLICY_COMPARE_RE = re.compile(
    r"("
    # "full/whole/entire compliance review … against our policies"
    r"\b(full|whole|entire|complete)\b.*\b(review|compliance)\b.*"
    r"\b(polic\w*|playbook|knowledge\s*base|company\s+standard)\b"
    r"|"
    # "review the whole/entire contract against our indexed policies"
    r"\breview\b.*\b(full|whole|entire|complete)\b.*"
    r"\b(polic\w*|playbook|knowledge\s*base|company\s+standard)\b"
    r"|"
    r"\b(compliance\s+review|red\s*flags?)\b.*"
    r"\b(polic\w*|playbook|knowledge\s*base|company\s+standard)\b"
    r"|"
    r"\bany\s+red\s*flags?\b.*\b(agreement|contract)\b"
    r")",
    re.IGNORECASE | re.DOTALL,
)


class ReviewRouter(BaseAgent):
    """Single integration point for the review lane (4 cases)."""

    agent_type = "review"

    def __init__(
        self,
        *,
        case2_agent: BaseAgent,
        intent_llm: IntentLLM | None = None,
        case1_agent: BaseAgent | None = None,
        case3_agent: BaseAgent | None = None,
        case4_agent: BaseAgent | None = None,
        hooks: HookRegistry | None = None,
    ) -> None:
        super().__init__(hooks=hooks)
        self._intent_llm: IntentLLM = intent_llm or FixedIntentLLM(mode="policy_compare")
        self._case_agents: dict[ReviewMode, BaseAgent | None] = {
            "contract_qa": case1_agent,
            "policy_compare": case2_agent,
            "scoped_check": case3_agent,
            "adhoc_test": case4_agent,
        }

    async def execute(self, request: AgentRequest) -> AgentResponse:
        """Resolve review mode, then dispatch to the matching case agent."""
        context = request.effective_context()
        signals = _collect_signals(request, context)
        decision = await self._resolve_mode(request, context, signals)

        if decision.routing_unavailable:
            logger.info(
                "review_routing_unavailable reason=%s fail_reason=%s thread_id=%s",
                decision.reason,
                decision.intent_fail_reason,
                request.thread_id,
            )
            return apply_response_envelope(
                self._routing_unavailable_response(request, decision),
                review_mode=None,
            )

        logger.info(
            "review_routing_decision mode=%s source=%s confidence=%.2f retries=%s",
            decision.mode,
            decision.intent_source,
            decision.confidence,
            decision.llm_retry_count,
        )

        response = await self._dispatch(request, decision)
        warnings = _routing_warnings(decision.mode, signals)
        if warnings:
            artifacts = dict(response.artifacts or {})
            existing = list(artifacts.get("routing_warnings") or [])
            for w in warnings:
                if w not in existing:
                    existing.append(w)
            artifacts["routing_warnings"] = existing
            response.artifacts = artifacts
        mode = str((response.artifacts or {}).get("review_mode") or decision.mode)
        return apply_response_envelope(response, review_mode=mode)

    async def _resolve_mode(
        self,
        request: AgentRequest,
        context: dict[str, Any],
        signals: dict[str, Any],
    ) -> ReviewModeDecision:
        # 1) Explicit mode always wins (client/UI override). Soft warnings only.
        explicit = normalize_review_mode(
            str(context.get("review_mode") or "") or None
        )
        if explicit is not None:
            return ReviewModeDecision(
                mode=explicit,
                confidence=1.0,
                reason="explicit_mode",
                intent_source="explicit",
                rationale="context.review_mode",
                signals=signals,
            )

        has_contract_text = bool(signals.get("has_contract_text"))
        has_pasted = bool(signals.get("has_pasted_policies"))
        has_request_quote = bool(signals.get("has_request_quote"))

        # 2) Sole structural hard rule (production safety for ingest):
        # pasted contract + pasted policies, and no *request* quote → Case 4.
        # Session-only leftover quotes must NOT block this (avoids stale-scope steal).
        # If the client sends a fresh contract_quote, defer to the intent LLM
        # so Case 3 vs Case 4 stays dynamic.
        if has_pasted and has_contract_text and not has_request_quote:
            return ReviewModeDecision(
                mode="adhoc_test",
                confidence=1.0,
                reason="hard_rule",
                intent_source="fallback",
                rationale="pasted_policies_and_contract_text_without_request_quote",
                signals=signals,
            )

        # 3) Explicit full/compliance review against indexed policies → Case 2.
        # Prevents the intent LLM from collapsing these into contract_qa.
        has_contract = bool(signals.get("has_contract"))
        if (
            has_contract
            and not has_pasted
            and not has_request_quote
            and _looks_like_full_policy_compare(request.query or "")
        ):
            return ReviewModeDecision(
                mode="policy_compare",
                confidence=1.0,
                reason="hard_rule",
                intent_source="fallback",
                rationale="full_compliance_review_against_indexed_policies",
                signals=signals,
            )

        # 4) Everything else: intent LLM (Case 1 / 2 / 3 / 4 when ambiguous)
        return await self._intent_llm.classify(request.query or "", signals=signals)

    async def _dispatch(
        self,
        request: AgentRequest,
        decision: ReviewModeDecision,
    ) -> AgentResponse:
        mode = decision.mode
        agent = self._case_agents.get(mode)

        if mode not in IMPLEMENTED_MODES or agent is None:
            return apply_response_envelope(
                self._unimplemented_response(request, decision),
                review_mode=mode,
            )

        response = await agent.execute(request)
        return self._attach_mode_artifacts(response, decision)

    def _routing_unavailable_response(
        self,
        request: AgentRequest,
        decision: ReviewModeDecision,
    ) -> AgentResponse:
        return AgentResponse(
            agent=self.agent_type,
            task_type="review",
            success=False,
            error="Review routing is temporarily unavailable. Please retry in a few seconds.",
            thread_id=request.thread_id,
            artifacts={
                "error_code": ERROR_ROUTING_UNAVAILABLE,
                "response_usable": False,
                "intent_source": "unavailable",
                "intent_fail_reason": decision.intent_fail_reason,
                "intent_rationale": decision.rationale,
                "review_mode_reason": decision.reason,
                "llm_retry_count": decision.llm_retry_count,
                "signals": decision.signals,
            },
        )

    def _unimplemented_response(
        self,
        request: AgentRequest,
        decision: ReviewModeDecision,
    ) -> AgentResponse:
        mode = decision.mode
        return AgentResponse(
            agent=self.agent_type,
            task_type="review",
            success=False,
            error=f"review_mode '{mode}' is not implemented yet",
            thread_id=request.thread_id,
            artifacts={
                "review_mode": mode,
                "review_mode_reason": decision.reason,
                "review_mode_confidence": decision.confidence,
                "intent_source": decision.intent_source,
                "intent_rationale": decision.rationale,
                "error_code": ERROR_NOT_IMPLEMENTED,
                "response_usable": False,
                "signals": decision.signals,
            },
        )

    @staticmethod
    def _attach_mode_artifacts(
        response: AgentResponse,
        decision: ReviewModeDecision,
    ) -> AgentResponse:
        artifacts = dict(response.artifacts or {})
        artifacts.update(
            {
                "review_mode": decision.mode,
                "review_mode_reason": decision.reason,
                "review_mode_confidence": decision.confidence,
                "intent_source": decision.intent_source,
                "intent_rationale": decision.rationale,
                "signals": decision.signals,
            }
        )
        response.artifacts = artifacts
        return response


def _routing_warnings(mode: ReviewMode, signals: dict[str, Any]) -> list[str]:
    """Soft diagnostics for explicit/odd combos — never blocks dispatch."""
    warnings: list[str] = []
    if mode == "scoped_check" and not signals.get("has_contract"):
        warnings.append("scoped_check_without_contract")
    if mode == "scoped_check" and not (
        signals.get("has_pasted_policies") or signals.get("has_policy_ids")
    ):
        warnings.append("scoped_check_without_policy_signal")
    if mode == "adhoc_test" and not signals.get("has_pasted_policies"):
        warnings.append("adhoc_test_without_pasted_policies")
    if mode == "adhoc_test" and not signals.get("has_contract_text"):
        warnings.append("adhoc_test_without_contract_text")
    if mode == "contract_qa" and not signals.get("has_contract_text"):
        warnings.append("contract_qa_without_contract_text")
    return warnings


def _looks_like_full_policy_compare(query: str) -> bool:
    """True for unambiguous whole-contract compliance / red-flag review asks."""
    text = (query or "").strip()
    if not text:
        return False
    return bool(_FULL_POLICY_COMPARE_RE.search(text))


def _collect_signals(request: AgentRequest, context: dict[str, Any]) -> dict[str, Any]:
    """Facts for the intent LLM + thin hard-rule inputs.

    Request-layer quote/section are separated from session leftovers so stale
    matter scope cannot force Case 3 via hard rules.
    """
    session_block = context.get("session") or {}
    matter = session_block.get("matter") or {}
    if not isinstance(matter, dict):
        matter = {}

    contract_id = (
        request.contract_document_id
        or context.get("contract_document_id")
        or matter.get("contract_document_id")
        or ""
    )
    contract_text = (
        request.contract_text or context.get("contract_text") or matter.get("contract_text") or ""
    )
    policy_ids = (
        request.policy_document_ids
        or context.get("policy_document_ids")
        or matter.get("policy_document_ids")
        or []
    )
    policies = resolve_pasted_policies(request, context)
    has_pasted = has_pasted_policy_text(policies)

    # Request-layer only (not matter) — fresh client intent for this turn
    request_quote = str(context.get("contract_quote") or "").strip()
    request_section = str(context.get("section_id") or "").strip()
    # Session leftovers — informational for the LLM only
    session_quote = str(matter.get("contract_quote") or "").strip()
    session_section = str(matter.get("section_id") or "").strip()

    has_contract_text = bool(str(contract_text).strip())
    has_contract_id = bool(str(contract_id).strip())
    has_request_quote = bool(request_quote)
    has_request_section = bool(request_section)
    has_session_quote = bool(session_quote) and not has_request_quote
    has_session_section = bool(session_section) and not has_request_section

    return {
        "has_contract": has_contract_id or has_contract_text,
        "has_contract_text": has_contract_text,
        "has_policy_ids": bool(policy_ids),
        "has_pasted_policies": has_pasted,
        # Backward-compatible aggregate (request preferred)
        "has_quote_or_section": bool(
            request_quote or request_section or session_quote or session_section
        ),
        "has_request_quote": has_request_quote,
        "has_request_section_id": has_request_section,
        "has_session_quote": has_session_quote,
        "has_session_section_id": has_session_section,
    }
