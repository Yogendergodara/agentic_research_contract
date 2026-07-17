"""Case 1 — Contract Q&A over contract_text (chat history + memory)."""

from __future__ import annotations

from typing import Any

from legal_ai_platform.agents.base.base_agent import BaseAgent
from legal_ai_platform.agents.contracts.qa_llm import ContractQaLLM, ContractQaResult, HttpContractQaLLM
from legal_ai_platform.agents.contracts.quote_check import (
    NO_CONTRACT_ID_ONLY_SUMMARY,
    NO_CONTRACT_SUMMARY,
    QUOTE_MISSING_SUMMARY,
    QUOTE_VERIFY_FAILED_SUMMARY,
    TRUNCATION_NOTE,
    needs_quote,
    quote_ok,
)
# Shared truncate helper (Case 3) — layering debt accepted for Case 1 ops polish.
from legal_ai_platform.agents.review.scoped_truncate import window_contract_text
from legal_ai_platform.models.agent import AgentRequest, AgentResponse
from legal_ai_platform.observability.hooks import HookRegistry
from review_agent.services.review_trust_precedence import (
    compute_legacy_success_case1,
    compute_response_usable_case1,
)

DEFAULT_HISTORY_TURNS = 10
DEFAULT_MAX_CONTRACT_CHARS = 80_000
DEFAULT_HISTORY_MAX_CHARS = 8_000
DEFAULT_MEMORY_MAX_CHARS = 2_000
PER_TURN_MAX = 1_500

ERROR_REASONS = frozenset(
    {
        "llm_error",
        "missing_api_key",
        "unparseable_llm_json",
        "empty_summary",
    }
)


class ContractAgent(BaseAgent):
    """Answer questions from pasted/session contract_text only (no policies, no DB id)."""

    agent_type = "contract"

    def __init__(
        self,
        *,
        qa_llm: ContractQaLLM | None = None,
        max_contract_chars: int = DEFAULT_MAX_CONTRACT_CHARS,
        history_turns: int = DEFAULT_HISTORY_TURNS,
        history_max_chars: int = DEFAULT_HISTORY_MAX_CHARS,
        memory_max_chars: int = DEFAULT_MEMORY_MAX_CHARS,
        strict_success: bool = False,
        hooks: HookRegistry | None = None,
    ) -> None:
        super().__init__(hooks=hooks)
        self._qa_llm: ContractQaLLM = qa_llm or HttpContractQaLLM()
        self._max_contract_chars = max_contract_chars
        self._history_turns = history_turns
        self._history_max_chars = history_max_chars
        self._memory_max_chars = memory_max_chars
        self._strict_success = strict_success

    async def execute(self, request: AgentRequest) -> AgentResponse:
        context = request.effective_context()
        full_contract = _resolve_contract_text(request, context)
        truncation: dict[str, Any] = {
            "applied": False,
            "mode": "none",
            "kept_chars": 0,
            "original_chars": 0,
            "window_start": 0,
            "window_end": 0,
        }

        if not full_contract:
            has_id = bool(
                request.contract_document_id
                or (context.get("contract_document_id"))
                or ((context.get("session") or {}).get("matter") or {}).get(
                    "contract_document_id"
                )
            )
            reason = "contract_id_only" if has_id else "no_contract"
            summary = NO_CONTRACT_ID_ONLY_SUMMARY if has_id else NO_CONTRACT_SUMMARY
            payload = _empty_qa_payload(
                summary=summary,
                not_found_reason=reason,
                truncation=truncation,
            )
            usable, success = _finalize_contract_qa_success(payload, self._strict_success)
            return AgentResponse(
                agent=self.agent_type,
                task_type="review",
                output=payload["summary"],
                success=success,
                thread_id=request.thread_id,
                artifacts={"contract_qa": payload, "response_usable": usable},
            )

        user_quote = _resolve_user_quote(context)
        section_id = _resolve_section_id(context)
        contract_for_llm, truncation = window_contract_text(
            full_contract,
            self._max_contract_chars,
            contract_quote=user_quote,
            section_id=section_id,
            query=request.query or "",
        )

        history_text = _format_history(
            context,
            limit=self._history_turns,
            max_chars=self._history_max_chars,
        )
        memory_text = _format_memory(context, max_chars=self._memory_max_chars)

        result = await self._qa_llm.answer(
            query=request.query or "",
            contract_text=contract_for_llm,
            history_text=history_text,
            memory_text=memory_text,
        )
        # Quote evidence = full contract (DA lock); window is LLM input only.
        payload = _apply_grounding(result, full_contract, truncation)

        if truncation.get("applied"):
            summary = str(payload["summary"])
            if TRUNCATION_NOTE.strip() not in summary:
                payload["summary"] = summary.rstrip() + TRUNCATION_NOTE

        usable, success = _finalize_contract_qa_success(payload, self._strict_success)
        return AgentResponse(
            agent=self.agent_type,
            task_type="review",
            output=str(payload["summary"]),
            success=success,
            thread_id=request.thread_id,
            artifacts={"contract_qa": payload, "response_usable": usable},
        )


def _finalize_contract_qa_success(
    payload: dict[str, Any],
    strict_success: bool,
) -> tuple[bool, bool]:
    outcome = str(payload.get("outcome") or "")
    usable = compute_response_usable_case1(outcome=outcome)
    success = compute_legacy_success_case1(response_usable=usable, strict=strict_success)
    return usable, success


def _resolve_contract_text(request: AgentRequest, context: dict[str, Any]) -> str:
    session_block = context.get("session") or {}
    matter = session_block.get("matter") or {}
    raw = (
        request.contract_text
        or context.get("contract_text")
        or matter.get("contract_text")
        or ""
    )
    return str(raw).strip()


def _resolve_user_quote(context: dict[str, Any]) -> str:
    matter = ((context.get("session") or {}).get("matter") or {})
    return str(context.get("contract_quote") or matter.get("contract_quote") or "").strip()


def _resolve_section_id(context: dict[str, Any]) -> str | None:
    matter = ((context.get("session") or {}).get("matter") or {})
    raw = context.get("section_id") or matter.get("section_id")
    cleaned = str(raw).strip() if raw else ""
    return cleaned or None


def _format_history(
    context: dict[str, Any],
    *,
    limit: int,
    max_chars: int = DEFAULT_HISTORY_MAX_CHARS,
) -> str:
    session_block = context.get("session") or {}
    turns = session_block.get("transcript_recent") or []
    if not isinstance(turns, list) or not turns:
        return ""
    selected = turns[-limit:] if limit > 0 else turns
    lines: list[str] = []
    for turn in selected:
        if not isinstance(turn, dict):
            continue
        role = str(turn.get("role") or "user")
        content = str(turn.get("content") or "").strip()
        if content:
            lines.append(f"{role}: {content[:PER_TURN_MAX]}")
    if max_chars > 0:
        while lines and len("\n".join(lines)) > max_chars:
            lines.pop(0)
    return "\n".join(lines)


def _format_memory(
    context: dict[str, Any],
    *,
    max_chars: int = DEFAULT_MEMORY_MAX_CHARS,
) -> str:
    session_block = context.get("session") or {}
    snippets = session_block.get("memory_snippets") or context.get("memory_snippets") or ""
    text = str(snippets).strip()
    if max_chars > 0:
        return text[:max_chars]
    return text


def _derive_outcome(
    *,
    found: bool,
    not_found_reason: str | None,
    raw_ok: bool = True,
) -> str:
    if not raw_ok or (not_found_reason or "") in ERROR_REASONS:
        return "error"
    if found:
        return "answered"
    return "not_found"


def _empty_qa_payload(
    *,
    summary: str,
    not_found_reason: str,
    truncation: dict[str, Any],
) -> dict[str, Any]:
    return {
        "question_type": "explain",
        "found": False,
        "summary": summary,
        "section_id": None,
        "section_title": None,
        "contract_quote": "",
        "confidence": 0.0,
        "not_found_reason": not_found_reason,
        "suggestions": [],
        "truncation": truncation,
        "outcome": _derive_outcome(
            found=False,
            not_found_reason=not_found_reason,
            raw_ok=True,
        ),
    }


def _apply_grounding(
    result: ContractQaResult,
    full_contract: str,
    truncation: dict[str, Any],
) -> dict[str, Any]:
    question_type = result.question_type
    found = bool(result.found)
    summary = result.summary
    quote = result.contract_quote or ""
    not_found_reason = result.not_found_reason
    suggestions = list(result.suggestions or [])[:3]
    confidence = float(result.confidence)
    raw_ok = bool(result.raw_ok)

    if not raw_ok:
        found = False
        quote = ""
        suggestions = []
        confidence = 0.0
        not_found_reason = result.error_reason or not_found_reason or "llm_error"
    elif not found:
        quote = ""
    elif quote and not quote_ok(quote, full_contract):
        found = False
        quote = ""
        not_found_reason = "quote_not_in_contract"
        summary = QUOTE_VERIFY_FAILED_SUMMARY
        suggestions = []
        confidence = 0.0
    elif found and needs_quote(question_type) and not quote.strip():
        found = False
        quote = ""
        not_found_reason = "quote_missing"
        summary = QUOTE_MISSING_SUMMARY
        suggestions = []
        confidence = 0.0

    # Never return a failing non-empty quote (evidence = full contract).
    if quote and not quote_ok(quote, full_contract):
        quote = ""
        found = False
        not_found_reason = not_found_reason or "quote_not_in_contract"
        summary = QUOTE_VERIFY_FAILED_SUMMARY
        suggestions = []

    return {
        "question_type": question_type,
        "found": found,
        "summary": summary,
        "section_id": result.section_id if found else None,
        "section_title": result.section_title if found else None,
        "contract_quote": quote,
        "confidence": confidence,
        "not_found_reason": not_found_reason,
        "suggestions": suggestions,
        "truncation": truncation,
        "outcome": _derive_outcome(
            found=found,
            not_found_reason=not_found_reason,
            raw_ok=raw_ok,
        ),
    }
