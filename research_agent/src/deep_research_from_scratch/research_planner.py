"""Pre-retrieval research planning."""

from __future__ import annotations

from deep_research_from_scratch.validation.models import (
    ResearchPlan,
    ResearchPlanStep,
    ResolvedEntity,
)

_CRIMINAL_CHECKLIST = [
    "Facts",
    "Charges",
    "Trial",
    "Appeal",
    "Current Status",
    "Holding",
    "Sentence",
    "Legal Significance",
]

_STATUTE_CHECKLIST = [
    "Definitions",
    "Applicability",
    "Rights",
    "Obligations",
    "Enforcement",
    "Penalties",
]

_CONSTITUTIONAL_CHECKLIST = [
    "Constitutional question",
    "Bench composition",
    "Majority holding",
    "Dissent",
    "Subsequent development",
    "Current status",
]

_CORPORATE_CHECKLIST = [
    "Regulatory framework",
    "Key facts",
    "Charges/allegations",
    "Judicial/regulatory orders",
    "Penalties",
    "Current status",
]


def _topic_type(resolved: ResolvedEntity | None, brief: str) -> str:
    if resolved:
        if resolved.entity_type == "statute":
            return "statute"
        if resolved.domain == "constitutional":
            return "constitutional"
        if resolved.domain == "corporate":
            return "corporate"
        if resolved.domain in ("criminal", "civil"):
            return "criminal_case"
    brief_low = (brief or "").lower()
    if any(w in brief_low for w in ("act", "section", "statute", "rules")):
        return "statute"
    if any(w in brief_low for w in ("article", "constitutional", "fundamental")):
        return "constitutional"
    if any(w in brief_low for w in ("sebi", "company", "corporate", "fraud")):
        return "corporate"
    return "criminal_case"


def _checklist_for(topic: str) -> list[str]:
    return {
        "statute": _STATUTE_CHECKLIST,
        "constitutional": _CONSTITUTIONAL_CHECKLIST,
        "corporate": _CORPORATE_CHECKLIST,
    }.get(topic, _CRIMINAL_CHECKLIST)


def generate_research_plan(
    brief: str,
    resolved: ResolvedEntity | None = None,
) -> ResearchPlan:
    """Build an ordered research plan before retrieval begins."""
    topic = _topic_type(resolved, brief)
    checklist = _checklist_for(topic)
    entity_name = resolved.entity if resolved else brief[:120]

    steps: list[ResearchPlanStep] = []

    if resolved and resolved.landmark_candidates:
        steps.append(
            ResearchPlanStep(
                order=1,
                objective=f"Identify landmark proceedings for {entity_name}",
                coverage_targets=["Legal Significance", "Holding"],
                search_hints=resolved.landmark_candidates[:4],
            )
        )

    if topic == "criminal_case":
        objectives = [
            ("Identify major proceedings and charges", ["Charges", "Facts"]),
            ("Find conviction/acquittal and sentence", ["Sentence", "Holding"]),
            ("Find appeals and current status", ["Appeal", "Current Status"]),
        ]
    elif topic == "statute":
        objectives = [
            ("Locate governing statute and definitions", ["Definitions", "Applicability"]),
            ("Identify rights, obligations, and penalties", ["Rights", "Obligations", "Penalties"]),
        ]
    elif topic == "constitutional":
        objectives = [
            ("Find leading Supreme Court judgment", ["Majority holding"]),
            ("Map subsequent development", ["Current status"]),
        ]
    else:
        objectives = [
            ("Identify regulatory framework and key facts", checklist[:2]),
            ("Find orders, penalties, and current status", checklist[-2:]),
        ]

    start_order = len(steps) + 1
    for i, (objective, targets) in enumerate(objectives, start=start_order):
        hints = list(resolved.expanded_search_terms[:2]) if resolved else []
        steps.append(
            ResearchPlanStep(
                order=i,
                objective=objective,
                coverage_targets=targets,
                search_hints=hints,
            )
        )

    # Ensure full checklist represented in final step
    steps.append(
        ResearchPlanStep(
            order=len(steps) + 1,
            objective="Verify coverage completeness",
            coverage_targets=checklist,
            search_hints=list(resolved.expanded_search_terms[2:5]) if resolved else [],
        )
    )

    summary = f"Research plan for {entity_name} ({topic}): {len(steps)} steps."
    return ResearchPlan(steps=steps, topic_type=topic, summary=summary)


def format_plan_for_prompt(plan: ResearchPlan | None) -> str:
    if not plan or not plan.steps:
        return ""
    lines = [f"Research Plan ({plan.topic_type}): {plan.summary}", ""]
    for step in plan.steps:
        targets = ", ".join(step.coverage_targets) if step.coverage_targets else "—"
        lines.append(f"{step.order}. {step.objective} [cover: {targets}]")
    return "\n".join(lines)
