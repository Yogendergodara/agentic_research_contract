"""Extract contract obligations from sections (Phase R1)."""

from __future__ import annotations

import asyncio
import logging
import random
from pathlib import Path

from document_core.schemas.chunk import IndexedChunk
from review_agent.config import ReviewSettings, get_settings
from review_agent.models.llm_gateway import get_review_model, invoke_structured
from review_agent.schemas.obligation import (
    BatchObligationExtractResult,
    ContractObligation,
    ObligationExtractResult,
)
from review_agent.services.named_policy_routing import extract_named_policy_title_keys
from review_agent.resilience.failure_policy import note_batch_llm_failure, should_batch_single_retry
from review_agent.services.obligation_boilerplate import (
    infer_obligation_boilerplate,
    section_title_is_boilerplate,
)
from review_agent.services.section_retrieval_llm_queries import (
    _EXTRACT_RETRIEVAL_QUERIES_SYSTEM_BLOCK,
    sanitize_section_retrieval_queries,
)

logger = logging.getLogger(__name__)

_PROMPT_PATH = Path(__file__).resolve().parent.parent / "prompts" / "obligation_extract.md"


def _split_prompt(raw: str) -> tuple[str, str]:
    parts = raw.split("## USER", 1)
    system = parts[0].replace("## SYSTEM", "").strip()
    user = parts[1].strip() if len(parts) > 1 else ""
    return system, user


def _system_prompt_for_extract(cfg: ReviewSettings) -> str:
    template = _PROMPT_PATH.read_text(encoding="utf-8")
    system_tpl, _ = _split_prompt(template)
    if cfg.section_retrieval_llm_queries_from_extract:
        return f"{system_tpl}\n\n{_EXTRACT_RETRIEVAL_QUERIES_SYSTEM_BLOCK}"
    return system_tpl


def _fallback_obligations(section: IndexedChunk) -> list[ContractObligation]:
    body = (section.text or "").strip()
    if not body:
        return []
    title = section.title or section.section_id
    boilerplate = section_title_is_boilerplate(title)
    mentions = extract_named_policy_title_keys(body)
    if mentions:
        boilerplate = False
    return [
        ContractObligation(
            obligation_id=f"{section.section_id}-o0",
            section_id=section.section_id,
            text=body,
            char_start=0,
            char_end=len(body),
            obligation_type="boilerplate" if boilerplate else "general",
            is_boilerplate=boilerplate,
            explicit_policy_mentions=mentions,
            extract_source="fallback",
        )
    ]


def _finalize_obligation(
    section: IndexedChunk,
    *,
    index: int,
    text: str,
    obligation_type: str,
    explicit_policy_mentions: list[str],
    extract_source: str,
) -> ContractObligation:
    body = section.text or ""
    start = body.find(text) if text else -1
    if start < 0:
        start = 0
        span_text = body
    else:
        span_text = text
    end = start + len(span_text)
    title = section.title or section.section_id
    mentions = list(explicit_policy_mentions) or extract_named_policy_title_keys(span_text)
    if mentions:
        boilerplate = False
    else:
        boilerplate = (
            infer_obligation_boilerplate(
                text=span_text,
                section_title=title,
                obligation_type=obligation_type,
            )
            or section_title_is_boilerplate(title)
        )
    return ContractObligation(
        obligation_id=f"{section.section_id}-o{index}",
        section_id=section.section_id,
        text=span_text,
        char_start=start,
        char_end=end,
        obligation_type=obligation_type or ("boilerplate" if boilerplate else "general"),
        is_boilerplate=boilerplate,
        explicit_policy_mentions=mentions,
        extract_source=extract_source,  # type: ignore[arg-type]
    )


def _sections_user_block(sections: list[IndexedChunk], max_chars: int) -> str:
    blocks: list[str] = []
    for section in sections:
        body = (section.text or "")[:max_chars]
        blocks.append(
            f"### Section {section.section_id}\n"
            f"Title: {section.title or section.section_id}\n"
            f"Body:\n{body}\n"
        )
    return "\n".join(blocks)


def _collect_retrieval_queries(
    *,
    section: IndexedChunk,
    raw_queries: list[str] | None,
    cfg: ReviewSettings,
) -> tuple[list[str], int]:
    if not cfg.section_retrieval_llm_queries_from_extract:
        return [], 0
    return sanitize_section_retrieval_queries(
        raw_queries,
        section_title=section.title or section.section_id,
        max_queries=cfg.section_retrieval_llm_query_max_queries,
        max_chars=cfg.section_retrieval_llm_query_max_chars,
        min_chars=cfg.section_retrieval_llm_query_min_chars,
        min_tokens=cfg.section_retrieval_llm_query_min_tokens,
    )


async def _extract_sections_batch(
    batch: list[IndexedChunk],
    *,
    cfg: ReviewSettings,
    system_tpl: str,
) -> tuple[list[ContractObligation], int, dict[str, list[str]], int]:
    user = _sections_user_block(batch, cfg.obligation_extract_max_section_chars)
    queries_hint = ""
    if cfg.section_retrieval_llm_queries_from_extract:
        queries_hint = ', "retrieval_queries": ["policy-oriented search phrase"]'
    if len(batch) == 1:
        user += (
            "\n\nReturn JSON for this section only (per Output shape in system prompt)."
        )
        if cfg.section_retrieval_llm_queries_from_extract:
            user += " Include optional retrieval_queries when instructed."
    else:
        user += (
            "\n\nMultiple sections above — return JSON: {\"sections\": "
            "[{\"section_id\": \"...\", \"obligations\": [{\"index\": 0, "
            "\"text\": \"...\", \"obligation_type\": \"...\", "
            "\"explicit_policy_mentions\": []}]"
            f"{queries_hint}"
            "}]}"
        )
    model = get_review_model(
        temperature=cfg.compliance_llm_temperature,
        max_tokens=cfg.compliance_llm_max_tokens,
    )
    result = await invoke_structured(
        model,
        BatchObligationExtractResult,
        system=system_tpl,
        user=user,
    )
    by_id = {section.section_id: section for section in batch}
    obligations: list[ContractObligation] = []
    returned_ids: set[str] = set()
    queries_by_id: dict[str, list[str]] = {}
    rejected_total = 0
    for item in result.sections:
        section = by_id.get(item.section_id)
        if section is None:
            continue
        returned_ids.add(item.section_id)
        accepted, rejected = _collect_retrieval_queries(
            section=section,
            raw_queries=list(item.retrieval_queries or []),
            cfg=cfg,
        )
        rejected_total += rejected
        if accepted:
            queries_by_id[section.section_id] = accepted
        if not item.obligations:
            obligations.extend(_fallback_obligations(section))
            continue
        for ob in item.obligations:
            obligations.append(
                _finalize_obligation(
                    section,
                    index=ob.index,
                    text=(ob.text or "").strip(),
                    obligation_type=(ob.obligation_type or "").strip(),
                    explicit_policy_mentions=list(ob.explicit_policy_mentions or []),
                    extract_source="llm",
                )
            )
    batch_backfill = 0
    if cfg.obligation_extract_backfill_missing_sections:
        for section in batch:
            if section.section_id not in returned_ids:
                obligations.extend(_fallback_obligations(section))
                batch_backfill += 1
    return obligations, batch_backfill, queries_by_id, rejected_total


async def extract_obligations_batch(
    sections: list[IndexedChunk],
    *,
    settings: ReviewSettings | None = None,
) -> ObligationExtractResult:
    cfg = settings or get_settings()
    if not sections:
        return ObligationExtractResult()

    sections = sorted(sections, key=lambda section: section.section_id)

    warnings: list[str] = []
    obligations: list[ContractObligation] = []
    extract_batch_failures = 0
    extract_single_retries = 0
    extract_single_recovered = 0
    system_tpl = _system_prompt_for_extract(cfg)
    section_retrieval_queries_by_id: dict[str, list[str]] = {}
    section_retrieval_llm_query_rejected = 0

    extract_section_backfill_count = 0
    for start in range(0, len(sections), cfg.obligation_extract_batch_size):
        batch = sections[start : start + cfg.obligation_extract_batch_size]
        try:
            batch_obs, batch_backfill, batch_queries, batch_rejected = await _extract_sections_batch(
                batch, cfg=cfg, system_tpl=system_tpl
            )
            obligations.extend(batch_obs)
            extract_section_backfill_count += batch_backfill
            section_retrieval_queries_by_id.update(batch_queries)
            section_retrieval_llm_query_rejected += batch_rejected
        except Exception as exc:  # noqa: BLE001
            extract_batch_failures += 1
            note_batch_llm_failure()
            logger.warning("obligation extract LLM failed for batch: %s", exc)
            warnings.append(f"obligation extract LLM failed: {exc}")
            if should_batch_single_retry(
                exc,
                batch_len=len(batch),
                batch_retry_enabled=cfg.obligation_extract_batch_retry_single,
                posture_enabled=cfg.llm_review_posture_enabled,
                stage="obligation_extract",
            ):
                for idx, section in enumerate(batch):
                    extract_single_retries += 1
                    if idx > 0:
                        await asyncio.sleep(0.8 + random.uniform(0, 0.7))
                    try:
                        recovered, single_backfill, single_queries, single_rejected = (
                            await _extract_sections_batch(
                                [section], cfg=cfg, system_tpl=system_tpl
                            )
                        )
                        obligations.extend(recovered)
                        extract_section_backfill_count += single_backfill
                        section_retrieval_queries_by_id.update(single_queries)
                        section_retrieval_llm_query_rejected += single_rejected
                        if recovered and recovered[0].extract_source == "llm":
                            extract_single_recovered += len(recovered)
                    except Exception as single_exc:  # noqa: BLE001
                        logger.warning(
                            "obligation extract single retry failed for %s: %s",
                            section.section_id,
                            single_exc,
                        )
                        obligations.extend(_fallback_obligations(section))
            else:
                for section in batch:
                    obligations.extend(_fallback_obligations(section))

    if not obligations:
        for section in sections:
            obligations.extend(_fallback_obligations(section))

    if cfg.obligation_extract_backfill_missing_sections:
        covered = {ob.section_id for ob in obligations}
        for section in sections:
            if section.section_id in covered:
                continue
            obligations.extend(_fallback_obligations(section))
            covered.add(section.section_id)
            extract_section_backfill_count += 1

    obligations.sort(key=lambda item: item.obligation_id)
    extract_sections_covered = len({ob.section_id for ob in obligations})

    if not cfg.section_retrieval_llm_queries_from_extract:
        section_retrieval_queries_by_id = {}
        section_retrieval_llm_query_rejected = 0

    return ObligationExtractResult(
        obligations=obligations,
        warnings=warnings,
        extract_batch_failures=extract_batch_failures,
        extract_single_retries=extract_single_retries,
        extract_single_recovered=extract_single_recovered,
        extract_section_backfill_count=extract_section_backfill_count,
        extract_sections_expected=len(sections),
        extract_sections_covered=extract_sections_covered,
        section_retrieval_queries_by_id=section_retrieval_queries_by_id,
        section_retrieval_llm_query_rejected=section_retrieval_llm_query_rejected,
    )
