"""Counsel highlights LLM — Feature 5 worth-seeing layer."""

from __future__ import annotations

import asyncio
import json
import logging
import math
import random
import re
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field, ValidationError

from document_core.schemas.compliance import ComplianceFinding, ComplianceStatus
from review_agent.config import ReviewSettings, get_settings
from review_agent.errors import LLMUnavailableError
from review_agent.models.llm_gateway import (
    _is_rate_limit_error,
    get_review_model,
    invoke_structured,
)
from review_agent.schemas.obligation import ContractObligation
from review_agent.schemas.review_artifact import CounselHighlightItem
from review_agent.services.quote_validate import anchor_quote_in_haystack, quote_is_substring
from review_agent.state.review_state import ReviewState

logger = logging.getLogger(__name__)

_PROMPT_PATH = Path(__file__).resolve().parent.parent / "prompts" / "counsel_highlights.md"

_COMMERCIAL_KEYWORDS = (
    "liab",
    "indemn",
    "terminat",
    "confidential",
    "privacy",
    "security",
    "payment",
    "assign",
    "renew",
    "intellectual",
    "damages",
    "breach",
)


class CounselHighlightLLMItem(BaseModel):
    highlight_id: str = ""
    section_id: str = ""
    obligation_id: str = ""
    topic: str = ""
    contract_quote: str = ""
    why_it_matters: str = ""
    suggestion: str = ""
    severity: str = "important"


class BatchCounselHighlightsResult(BaseModel):
    items: list[CounselHighlightLLMItem] = Field(default_factory=list)


def _split_prompt(raw: str) -> tuple[str, str]:
    parts = raw.split("## USER", 1)
    system = parts[0].replace("## SYSTEM", "").strip()
    user = parts[1].strip() if len(parts) > 1 else ""
    return system, user


def _normalize_ws(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip())


def _filter_obligations(
    raw_items: list[Any],
    *,
    max_inputs: int,
) -> list[ContractObligation]:
    """FIFO filter (boilerplate/empty/dedupe). Prefer `_select_obligations_for_highlights`."""
    seen: set[tuple[str, str]] = set()
    out: list[ContractObligation] = []
    for raw in raw_items:
        try:
            ob = raw if isinstance(raw, ContractObligation) else ContractObligation.model_validate(raw)
        except Exception:
            continue
        if ob.is_boilerplate:
            continue
        text = (ob.text or "").strip()
        if not text:
            continue
        key = (ob.section_id, _normalize_ws(text).lower())
        if key in seen:
            continue
        seen.add(key)
        out.append(ob)
        if max_inputs > 0 and len(out) >= max_inputs:
            break
    return out


def _non_compliant_sections(findings: list[ComplianceFinding]) -> set[str]:
    sections: set[str] = set()
    for finding in findings:
        if finding.status == ComplianceStatus.NON_COMPLIANT:
            sid = str(finding.contract_section_id or "").strip()
            if sid:
                sections.add(sid)
    return sections


def _inconclusive_sections(findings: list[ComplianceFinding]) -> set[str]:
    sections: set[str] = set()
    for finding in findings:
        if finding.status == ComplianceStatus.INCONCLUSIVE:
            sid = str(finding.contract_section_id or "").strip()
            if sid:
                sections.add(sid)
    return sections


def _score_obligation(ob: ContractObligation, inconclusive_sections: set[str]) -> int:
    score = 0
    hay = f"{ob.text} {ob.obligation_type}".lower()
    if any(keyword in hay for keyword in _COMMERCIAL_KEYWORDS):
        score += 3
    if ob.section_id in inconclusive_sections:
        score += 2
    if len((ob.text or "").strip()) >= 80:
        score += 1
    return score


def _select_obligations_for_highlights(
    raw_items: list[Any],
    *,
    max_inputs: int,
    non_compliant_sections: set[str],
    inconclusive_sections: set[str],
) -> list[ContractObligation]:
    """Prioritize commercial/inconclusive obligations; diversity blend; exclude NC sections."""
    seen: set[tuple[str, str]] = set()
    candidates: list[ContractObligation] = []
    for raw in raw_items:
        try:
            ob = raw if isinstance(raw, ContractObligation) else ContractObligation.model_validate(raw)
        except Exception:
            continue
        if ob.is_boilerplate:
            continue
        text = (ob.text or "").strip()
        if not text:
            continue
        if ob.section_id in non_compliant_sections:
            continue
        key = (ob.section_id, _normalize_ws(text).lower())
        if key in seen:
            continue
        seen.add(key)
        candidates.append(ob)

    if max_inputs <= 0 or len(candidates) <= max_inputs:
        return candidates

    scored = [
        (_score_obligation(ob, inconclusive_sections), idx, ob)
        for idx, ob in enumerate(candidates)
    ]
    by_score = sorted(scored, key=lambda row: (-row[0], row[1], row[2].obligation_id))
    score_slots = max(1, math.ceil(0.7 * max_inputs))
    selected: list[ContractObligation] = []
    selected_ids: set[str] = set()

    for _, _, ob in by_score:
        if len(selected) >= score_slots:
            break
        selected.append(ob)
        selected_ids.add(ob.obligation_id)

    for ob in candidates:
        if len(selected) >= max_inputs:
            break
        if ob.obligation_id in selected_ids:
            continue
        selected.append(ob)
        selected_ids.add(ob.obligation_id)

    return selected


def _finding_ids_for_section(section_id: str, findings: list[ComplianceFinding]) -> list[str]:
    return [
        f.finding_id
        for f in findings
        if str(f.contract_section_id or "").strip() == section_id
    ]


def _obligation_text_by_id(obligations: list[ContractObligation]) -> dict[str, str]:
    return {ob.obligation_id: ob.text for ob in obligations}


def _ground_quote(quote: str, haystack: str) -> tuple[str, bool]:
    cleaned = (quote or "").strip()
    if not cleaned or not haystack.strip():
        return "", False
    if quote_is_substring(cleaned, haystack):
        return cleaned, True
    anchored = anchor_quote_in_haystack(cleaned, haystack)
    if anchored and quote_is_substring(anchored, haystack):
        return anchored, True
    return "", False


def _build_obligations_block(
    obligations: list[ContractObligation],
    *,
    max_text_chars: int = 0,
) -> str:
    lines: list[str] = []
    for idx, ob in enumerate(obligations, start=1):
        text = (ob.text or "").strip()
        if max_text_chars > 0 and len(text) > max_text_chars:
            text = text[:max_text_chars].rstrip() + "…"
        if text:
            lines.append(
                f"{idx}. obligation_id={ob.obligation_id} section_id={ob.section_id} "
                f"type={ob.obligation_type or 'unspecified'}\n{text}"
            )
        else:
            lines.append(f"{idx}. obligation_id={ob.obligation_id} section_id={ob.section_id}")
    return "\n\n".join(lines) if lines else "(none)"


def _build_findings_index(findings: list[ComplianceFinding]) -> str:
    if not findings:
        return "(none)"
    lines: list[str] = []
    for f in findings:
        sid = str(f.contract_section_id or "").strip()
        lines.append(f"- finding_id={f.finding_id} section_id={sid} status={f.status.value}")
    return "\n".join(lines)


def _should_re_raise_llm_error(exc: BaseException) -> bool:
    if isinstance(exc, LLMUnavailableError):
        return True
    return _is_rate_limit_error(exc)


def _is_empty_response_error(exc: BaseException) -> bool:
    if isinstance(exc, ValueError) and "empty body" in str(exc).lower():
        return True
    return isinstance(exc, json.JSONDecodeError) and exc.pos == 0


def _is_parse_retryable(exc: BaseException) -> bool:
    if isinstance(exc, json.JSONDecodeError):
        return True
    if isinstance(exc, ValidationError):
        return True
    return _is_empty_response_error(exc)


def _is_quiet_soft_fail(exc: BaseException) -> bool:
    if _is_parse_retryable(exc):
        return True
    if isinstance(exc, ValueError) and "empty body" in str(exc).lower():
        return True
    return False


def _apply_soft_fail_stats(stats: dict[str, Any], exc: BaseException, *, parse_retries: int = 0) -> None:
    stats["llm_error"] = str(exc)[:200]
    stats["llm_soft_fail"] = True
    if parse_retries:
        stats["llm_parse_retries"] = parse_retries
    if _is_empty_response_error(exc):
        stats["llm_empty_response"] = True


def _log_counsel_highlights_failure(exc: BaseException) -> None:
    if _is_quiet_soft_fail(exc):
        logger.warning("counsel_highlights soft-fail: %s", exc)
        return
    logger.warning("counsel_highlights LLM failed: %s", exc, exc_info=True)


class _CounselHighlightsInvokeFailed(Exception):
    def __init__(self, cause: BaseException, *, parse_retries: int) -> None:
        super().__init__(str(cause))
        self.cause = cause
        self.parse_retries = parse_retries


async def _invoke_counsel_highlights_batch(
    model: Any,
    *,
    system: str,
    user: str,
    parse_retry: bool,
    retry_backoff_seconds: float = 0.5,
) -> tuple[BatchCounselHighlightsResult, int]:
    """Up to 2× invoke_structured; re-raise rate limits / circuit open."""
    max_attempts = 2 if parse_retry else 1
    parse_retries = 0
    last_exc: BaseException | None = None

    for attempt in range(max_attempts):
        try:
            result = await invoke_structured(
                model,
                BatchCounselHighlightsResult,
                system=system,
                user=user,
            )
            return result, parse_retries
        except Exception as exc:
            last_exc = exc
            if _should_re_raise_llm_error(exc):
                raise
            if parse_retry and _is_parse_retryable(exc) and attempt < max_attempts - 1:
                parse_retries += 1
                if _is_empty_response_error(exc) and retry_backoff_seconds > 0:
                    delay = retry_backoff_seconds + random.uniform(0, 0.3)
                    await asyncio.sleep(delay)
                continue
            raise _CounselHighlightsInvokeFailed(exc, parse_retries=parse_retries) from exc

    if last_exc is not None:
        raise _CounselHighlightsInvokeFailed(last_exc, parse_retries=parse_retries) from last_exc
    raise RuntimeError("counsel_highlights invoke loop exited without result")


async def run_counsel_highlights(
    state: ReviewState,
    *,
    findings: list[ComplianceFinding] | None = None,
    settings: ReviewSettings | None = None,
) -> tuple[list[CounselHighlightItem], str, dict[str, Any], list[str]]:
    """Return highlights, status, stats, warnings. Soft-fail on LLM errors."""
    cfg = settings or get_settings()
    warnings: list[str] = []
    stats: dict[str, Any] = {
        "ungrounded_dropped": 0,
        "duplicate_finding_dropped": 0,
        "input_obligation_count": 0,
    }

    if not cfg.counsel_highlights_enabled:
        return [], "skipped", stats, warnings

    final_findings = list(findings or state.get("grounded_findings") or [])
    non_compliant_sections = _non_compliant_sections(final_findings)
    inconclusive_sections = _inconclusive_sections(final_findings)
    obligations = _select_obligations_for_highlights(
        list(state.get("obligations") or []),
        max_inputs=cfg.counsel_highlights_max_obligation_inputs,
        non_compliant_sections=non_compliant_sections,
        inconclusive_sections=inconclusive_sections,
    )
    stats["input_obligation_count"] = len(obligations)

    if not obligations:
        return [], "empty", stats, warnings

    ob_by_id = _obligation_text_by_id(obligations)

    try:
        raw_prompt = _PROMPT_PATH.read_text(encoding="utf-8")
        system_tpl, user_tpl = _split_prompt(raw_prompt)
        system = system_tpl.format(max_items=cfg.counsel_highlights_max_items)
        user = user_tpl.format(
            max_items=cfg.counsel_highlights_max_items,
            obligations_block=_build_obligations_block(
                obligations,
                max_text_chars=cfg.counsel_highlights_obligation_text_max_chars,
            ),
            findings_index_block=_build_findings_index(final_findings),
        )
        model = get_review_model(
            temperature=cfg.compliance_llm_temperature,
            max_tokens=cfg.counsel_highlights_max_tokens,
        )
        result, parse_retries = await _invoke_counsel_highlights_batch(
            model,
            system=system,
            user=user,
            parse_retry=cfg.counsel_highlights_parse_retry,
            retry_backoff_seconds=cfg.counsel_highlights_retry_backoff_seconds,
        )
        if parse_retries:
            stats["llm_parse_retries"] = parse_retries
        raw_items = list(result.items)
    except _CounselHighlightsInvokeFailed as exc:
        _log_counsel_highlights_failure(exc.cause)
        warnings.append(f"counsel_highlights unavailable: {exc.cause}")
        _apply_soft_fail_stats(stats, exc.cause, parse_retries=exc.parse_retries)
        return [], "unavailable", stats, warnings
    except Exception as exc:
        if _should_re_raise_llm_error(exc):
            raise
        _log_counsel_highlights_failure(exc)
        warnings.append(f"counsel_highlights unavailable: {exc}")
        _apply_soft_fail_stats(stats, exc)
        return [], "unavailable", stats, warnings

    grounded: list[CounselHighlightItem] = []
    for idx, item in enumerate(raw_items):
        haystack = ob_by_id.get(item.obligation_id) or ""
        if not haystack:
            for ob in obligations:
                if ob.section_id == item.section_id:
                    haystack = ob.text
                    break
        quote, ok = _ground_quote(item.contract_quote, haystack)
        if not ok:
            stats["ungrounded_dropped"] = int(stats.get("ungrounded_dropped") or 0) + 1
            continue

        section_id = item.section_id or (item.obligation_id.split("-")[0] if item.obligation_id else "")
        if section_id in non_compliant_sections:
            stats["duplicate_finding_dropped"] = int(stats.get("duplicate_finding_dropped") or 0) + 1
            continue

        highlight_id = item.highlight_id or f"ch-{idx + 1:03d}"
        grounded.append(
            CounselHighlightItem(
                highlight_id=highlight_id,
                section_id=section_id,
                obligation_id=item.obligation_id or "",
                topic=(item.topic or "Contract provision")[:80],
                contract_quote=quote,
                why_it_matters=(item.why_it_matters or "")[:500],
                suggestion=(item.suggestion or "")[:300],
                severity=item.severity if item.severity in ("critical", "important", "info") else "important",
                grounded=True,
                related_finding_ids=_finding_ids_for_section(section_id, final_findings),
                duplicate_of_finding=False,
            )
        )
        if cfg.counsel_highlights_max_items > 0 and len(grounded) >= cfg.counsel_highlights_max_items:
            break

    if not grounded:
        return [], "empty", stats, warnings
    return grounded, "ok", stats, warnings
