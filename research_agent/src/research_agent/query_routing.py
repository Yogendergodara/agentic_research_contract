"""Query-type routing for latency budgets and model role selection.

Maps user queries into five operational classes (Prompt 1) and assigns an
existing ``model_config`` role plus optional statute fast-path eligibility.
Deterministic — no extra LLM call.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum
from typing import Any

from research_agent.config import config as app_config
from research_agent.research_classification import ResearchType


class QueryClass(str, Enum):
    """Five-tier query classification for routing."""

    STATUTE_LOOKUP = "statute_lookup"
    DEFINITION = "definition_query"
    SINGLE_CASE = "single_case_research"
    COMPARATIVE = "comparative_research"
    COMPLEX = "complex_analysis"


@dataclass(frozen=True)
class RouteDecision:
    """Routing outcome persisted on AgentState."""

    query_class: QueryClass
    confidence: float
    latency_budget: str
    model_role: str
    is_statute_fastpath: bool
    details: dict[str, str]


_SECTION_RE = re.compile(
    r"\b(?:section|§|s\.)\s*(\d+[A-Za-z]*(?:\([a-z0-9]+\))?)\b",
    re.IGNORECASE,
)
_STATUTE_ACT_RE = re.compile(
    r"\b("
    r"bns|bnss|bsa|ipc|crpc|cpc|iea|dpdp|"
    r"bharatiya\s+nyaya\s+sanhita|bharatiya\s+nagarik\s+suraksha\s+sanhita|"
    r"bharatiya\s+sakshya\s+adhiniyam|"
    r"indian\s+penal\s+code|code\s+of\s+criminal\s+procedure|"
    r"code\s+of\s+civil\s+procedure|indian\s+evidence\s+act|"
    r"constitution(?:\s+of\s+india)?|article\s+\d+|"
    r"arbitration(?:\s+and\s+conciliation)?\s+act|"
    r"(?:negotiable\s+instruments?|ni)\s+act|"
    r"(?:indian\s+)?contract\s+act|"
    r"companies\s+act|"
    r"consumer\s+protection\s+act|"
    r"information\s+technology\s+act|it\s+act,?\s+2000|"
    r"motor\s+vehicles\s+act|"
    r"transfer\s+of\s+property\s+act|"
    r"hindu\s+marriage\s+act|"
    r"specific\s+relief\s+act|"
    r"limitation\s+act|"
    r"income\s+tax\s+act"
    r")\b",
    re.IGNORECASE,
)
_ARTICLE_RE = re.compile(r"\barticle\s+(\d+[A-Za-z]*)\b", re.IGNORECASE)
_DEFINITION_RE = re.compile(
    r"\b(what\s+is|define|definition\s+of|meaning\s+of|explain)\b",
    re.IGNORECASE,
)
_CASE_V_RE = re.compile(
    r"\b[A-Z][A-Za-z0-9'&\.\-]+(?:\s+[A-Z][A-Za-z0-9'&\.\-]+)*\s+v\.?\s+"
    r"[A-Z][A-Za-z0-9'&\.\-]+(?:\s+[A-Z][A-Za-z0-9'&\.\-]+)*\b"
)
_COMPARATIVE_RE = re.compile(
    r"\b(compare|comparison|versus|vs\.?|evolution|evolved|trend|"
    r"judicial\s+trend|how\s+has\s+.+\s+(changed|evolved))\b",
    re.IGNORECASE,
)
# Section-referenced queries that need case law / procedure / grounds analysis —
# not a pure "what does this section say" lookup. These must not use statute fast-path.
_ANALYTICAL_STATUTE_RE = re.compile(
    r"\b("
    r"grounds?\b"
    r"|challenge\b"
    r"|set\s+aside\b"
    r"|quash\b"
    r"|appeal\b"
    r"|contest\b"
    r"|impugn\b"
    r"|remed(?:y|ies)\b"
    r"|relief\b"
    r"|procedure\b"
    r"|how\s+(?:to|can|do|does|should)\b"
    r"|under\s+what\s+(?:circumstances|conditions)\b"
    r"|when\s+can\b"
    r"|available\s+to\b"
    r"|entitled\s+to\b"
    r"|case\s+law\b"
    r"|precedent\b"
    r"|judicial\s+(?:trend|interpretation|development)s?\b"
    r"|supreme\s+court\b"
    r"|high\s+court\b"
    r"|analyze\b"
    r"|analysis\b"
    r"|implications?\b"
    r"|scope\s+of\b"
    r"|test\s+for\b"
    r"|requirements?\s+for\b"
    r"|conditions?\s+for\b"
    r"|permissible\b"
    r"|enforce(?:able|ment)\b"
    r"|defen[cs]e\b"
    r"|liabilit(?:y|ies)\b"
    r"|filing\b"
    r"|invoke\b"
    r"|rely\s+on\b"
    r"|distinction\b"
    r"|difference\b"
    r"|interpretation\b"
    r"|principles?\b"
    r"|jurisprudence\b"
    r")\b",
    re.IGNORECASE,
)

_ACT_ALIASES: dict[str, str] = {
    "bns": "bns",
    "bharatiya nyaya sanhita": "bns",
    "ipc": "ipc",
    "indian penal code": "ipc",
    "bnss": "bnss",
    "bharatiya nagarik suraksha sanhita": "bnss",
    "crpc": "crpc",
    "code of criminal procedure": "crpc",
    "cpc": "cpc",
    "bsa": "bsa",
    "iea": "iea",
    "dpdp": "dpdp",
    "bharatiya sakshya adhiniyam": "bsa",
    "code of civil procedure": "cpc",
    "indian evidence act": "iea",
    "constitution": "constitution",
    "constitution of india": "constitution",
    "arbitration act": "arbitration_act",
    "arbitration and conciliation act": "arbitration_act",
    "ni act": "ni_act",
    "negotiable instrument act": "ni_act",
    "negotiable instruments act": "ni_act",
    "contract act": "contract_act",
    "indian contract act": "contract_act",
    "companies act": "companies_act",
    "consumer protection act": "consumer_protection_act",
    "information technology act": "it_act",
    "it act 2000": "it_act",
    "it act, 2000": "it_act",
    "motor vehicles act": "mv_act",
    "transfer of property act": "tpa",
    "hindu marriage act": "hma",
    "specific relief act": "specific_relief_act",
    "limitation act": "limitation_act",
    "income tax act": "income_tax_act",
}


def _is_analytical_statute_query(text: str) -> bool:
    """True when a section-cited query needs full research, not statute-only fast-path."""
    return bool(_ANALYTICAL_STATUTE_RE.search(text or ""))


def _haystack(user_query: str, brief: str) -> str:
    return f"{user_query or ''}\n{brief or ''}".strip()


def parse_statute_reference(text: str) -> dict[str, str] | None:
    """Extract statute act code and section/article number from a query, if present."""
    hay = text or ""
    section_match = _SECTION_RE.search(hay)
    if section_match:
        act_match = _STATUTE_ACT_RE.search(hay)
        act_raw = re.sub(r"\s+", " ", (act_match.group(1) if act_match else "").lower().strip())
        act_code = _ACT_ALIASES.get(act_raw, act_raw.replace(" ", "_") if act_raw else "statute")
        return {
            "section": section_match.group(1).upper(),
            "statute": act_code,
            "statute_display": act_match.group(1) if act_match else "statute",
            "provision": "section",
        }
    article_match = _ARTICLE_RE.search(hay)
    if article_match:
        return {
            "section": article_match.group(1).upper(),
            "statute": "constitution",
            "statute_display": "Constitution of India",
            "provision": "article",
        }
    return None


def classify_query_class(
    user_query: str = "",
    brief: str = "",
    research_type: str | ResearchType | None = None,
    resolved_entity: Any | None = None,
) -> RouteDecision:
    """Classify query into one of five tiers and assign model role + budget."""
    if not app_config.ENABLE_QUERY_ROUTING:
        return RouteDecision(
            query_class=QueryClass.COMPLEX,
            confidence=0.0,
            latency_budget="20-60s",
            model_role="writer",
            is_statute_fastpath=False,
            details={},
        )

    text = _haystack(user_query, brief)
    text_lower = text.lower()
    details: dict[str, str] = {}

    rt: ResearchType | None = None
    if research_type:
        if isinstance(research_type, ResearchType):
            rt = research_type
        else:
            try:
                rt = ResearchType(str(research_type))
            except ValueError:
                rt = None

    entity_type = getattr(resolved_entity, "entity_type", None) or (
        resolved_entity.get("entity_type") if isinstance(resolved_entity, dict) else None
    )

    statute_ref = parse_statute_reference(text)
    has_section = statute_ref is not None
    is_definition = bool(_DEFINITION_RE.search(text)) and not has_section
    is_case_entity = entity_type == "case"
    is_case_pattern = bool(_CASE_V_RE.search(text)) or is_case_entity
    is_comparative = bool(_COMPARATIVE_RE.search(text)) or rt == ResearchType.COMPARATIVE_ANALYSIS

    if has_section or rt == ResearchType.STATUTORY_INTERPRETATION:
        if has_section and _is_analytical_statute_query(text):
            # e.g. "grounds to challenge under Section 34" — needs case law, not statute text only
            query_class = QueryClass.COMPLEX
            confidence = 0.78
        else:
            query_class = QueryClass.STATUTE_LOOKUP
            confidence = 0.92 if has_section else 0.75
        if statute_ref:
            details.update(statute_ref)
    elif is_definition or rt in (ResearchType.FACT_LOOKUP, ResearchType.EXPLANATION):
        query_class = QueryClass.DEFINITION
        confidence = 0.85
        term_match = re.search(
            r"(?:what\s+is|define|meaning\s+of|explain)\s+(.+?)(?:\?|$)",
            text,
            re.IGNORECASE,
        )
        if term_match:
            details["term"] = term_match.group(1).strip()[:120]
    elif is_case_pattern or rt == ResearchType.CASE_LAW_RESEARCH:
        query_class = QueryClass.SINGLE_CASE
        confidence = 0.88 if is_case_entity else 0.72
        if resolved_entity:
            name = getattr(resolved_entity, "entity", None) or (
                resolved_entity.get("entity") if isinstance(resolved_entity, dict) else ""
            )
            if name:
                details["case"] = str(name)
    elif is_comparative or rt in (
        ResearchType.COMPARATIVE_ANALYSIS,
        ResearchType.HISTORICAL_ANALYSIS,
        ResearchType.TREND_ANALYSIS,
    ):
        query_class = QueryClass.COMPARATIVE
        confidence = 0.80
        details["topic"] = (user_query or brief)[:120]
    else:
        query_class = QueryClass.COMPLEX
        confidence = 0.65
        details["domain"] = getattr(resolved_entity, "domain", None) or "general"

    latency_budget, model_role = _tier_mapping(query_class)

    is_fastpath = (
        app_config.ENABLE_STATUTE_FAST_PATH
        and query_class == QueryClass.STATUTE_LOOKUP
        and statute_ref is not None
        and not _is_analytical_statute_query(text)
    )

    return RouteDecision(
        query_class=query_class,
        confidence=confidence,
        latency_budget=latency_budget,
        model_role=model_role,
        is_statute_fastpath=is_fastpath,
        details=details,
    )


def _tier_mapping(query_class: QueryClass) -> tuple[str, str]:
    if query_class in (QueryClass.STATUTE_LOOKUP, QueryClass.DEFINITION):
        return "1-3s", "fast"
    if query_class in (QueryClass.SINGLE_CASE, QueryClass.COMPARATIVE):
        return "3-10s", "writer"
    return "20-60s", "reasoning"


def route_decision_to_state(decision: RouteDecision) -> dict[str, Any]:
    """Serialize a RouteDecision for LangGraph state updates."""
    return {
        "query_class": decision.query_class.value,
        "query_route_confidence": decision.confidence,
        "latency_budget": decision.latency_budget,
        "answer_model_role": decision.model_role,
        "is_statute_fastpath": decision.is_statute_fastpath,
        "query_route_details": decision.details,
    }
