"""Runtime review posture — auto-downshift parallel burst on large contracts (PCOV-1)."""

from __future__ import annotations

from review_agent.config import ReviewSettings, get_settings


def estimate_reviewable_section_count(
    contract_text: str | None,
    *,
    min_section_chars: int | None = None,
) -> int | None:
    """Quick parse count for runtime adjustment (no MCP). Returns None when text absent."""
    text = (contract_text or "").strip()
    if not text:
        return None
    cfg = get_settings()
    floor = min_section_chars if min_section_chars is not None else cfg.review_min_section_chars
    try:
        from uuid import uuid4

        from document_core.parser.text_parser import parse_text_to_tree

        tree = parse_text_to_tree(document_id=uuid4(), title="", text=text)
        return sum(
            1
            for section in tree.sections
            if len((section.text or "").strip()) >= floor
        )
    except Exception:
        return None


def apply_runtime_review_adjustments(
    settings: ReviewSettings,
    *,
    reviewable_sections: int | None,
) -> tuple[ReviewSettings, list[str]]:
    """Apply per-review settings overrides for large contracts. Returns (settings, warnings)."""
    if reviewable_sections is None or reviewable_sections < settings.runtime_auto_serial_section_threshold:
        return settings, []

    warnings: list[str] = []
    updates: dict[str, object] = {}

    if settings.review_pipeline_mode == "parallel_hybrid":
        updates["review_pipeline_mode"] = "serial"
        warnings.append(
            f"runtime:auto_serial sections={reviewable_sections} "
            f"(threshold={settings.runtime_auto_serial_section_threshold}) — "
            "downshifted parallel_hybrid to serial to reduce 429 risk"
        )

    if settings.section_compare_concurrency > 1:
        updates["section_compare_concurrency"] = 1
        warnings.append(
            f"runtime:compare_concurrency=1 sections={reviewable_sections} — "
            "serialized section compare batches"
        )

    if (
        reviewable_sections >= settings.runtime_large_contract_obligation_cap_sections
        and settings.max_obligations_per_review > settings.runtime_large_contract_obligation_cap
    ):
        updates["max_obligations_per_review"] = settings.runtime_large_contract_obligation_cap
        warnings.append(
            f"runtime:obligation_cap={settings.runtime_large_contract_obligation_cap} "
            f"sections={reviewable_sections}"
        )

    if not updates:
        return settings, warnings
    from review_agent.config import _apply_rate_limit_profile

    adjusted = settings.model_copy(update=updates)
    adjusted = _apply_rate_limit_profile(adjusted)
    return adjusted, warnings
