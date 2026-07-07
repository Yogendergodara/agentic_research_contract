"""Unified research failure mode."""

from __future__ import annotations

from deep_research_from_scratch.validation.models import ResearchFailure, ResearchFailureCode


def build_failure_report(failure: ResearchFailure) -> str:
    """Structured user-facing research incomplete report."""
    lines = [
        "**Research Incomplete**",
        "",
        failure.message,
        "",
    ]
    if failure.searches_attempted:
        lines.append("**What was searched:**")
        for q in failure.searches_attempted[:10]:
            lines.append(f"- {q}")
        lines.append("")
    if failure.required_sources:
        lines.append("**Additional sources required:**")
        for req in failure.required_sources:
            lines.append(f"- {req}")
        lines.append("")
    lines.append(
        "*No answer was generated from unverified or misaligned sources. "
        "Retry with a more specific query or verify retrieval connectivity.*"
    )
    return "\n".join(lines)


def make_failure(
    code: ResearchFailureCode,
    message: str,
    *,
    searches: list[str] | None = None,
    required: list[str] | None = None,
) -> ResearchFailure:
    return ResearchFailure(
        code=code,
        message=message,
        searches_attempted=list(searches or []),
        required_sources=list(required or []),
    )
