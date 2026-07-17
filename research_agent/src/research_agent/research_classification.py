"""Generic, domain-agnostic research-type classification and adaptive planning.

This module turns the platform from a single retrieve-and-summarize workflow
into an *adaptive* research system. Before planning and retrieval, every query
is classified into a research *type*; the type then drives:

    Phase 1  Research-Type Classification   -> classify_research_type()
    Phase 2  Adaptive Research Planning      -> build_research_type_plan()
    Phase 3  Retrieval Strategy Selection    -> get_retrieval_strategy()
    Phase 4  Coverage Requirements           -> required_coverage_dimensions()
    Phase 7  Synthesis Guidance              -> synthesis_guidance()

The classifier is deterministic (keyword/heuristic) by default so it adds **no
LLM latency**. It is intentionally domain-agnostic — it works for legal, policy,
technical, business, or historical queries — even though the surrounding
pipeline is tuned for Indian legal research.

Everything here is pure data + pure functions so it is trivially testable and
shared by BOTH the normal and deep research graphs (they both run through
``generate_research_plan_node``).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum


class ResearchType(str, Enum):
    """The 22 supported research task categories.

    Includes 6 Indian-law-specific types added in the law-firm-grade upgrade:
    - CASE_LAW_RESEARCH         (identifies governing case law for a legal issue)
    - STATUTORY_INTERPRETATION  (interprets statute text, scope, applicability)
    - REGULATORY_RESEARCH       (SEBI/RBI/IRDAI/MCA regulatory requirements)
    - CORPORATE_ADVISORY        (company law, governance, M&A, NCLT/NCLAT)
    - EMPLOYMENT_ADVISORY       (labour law, service law, POSH, ID Act)
    - LITIGATION_STRATEGY       (court strategy, jurisdiction, limitation, pleadings)

    ``str`` mixin so values serialize cleanly into LangGraph state / JSON.
    """

    FACT_LOOKUP = "Fact Lookup"
    EXPLANATION = "Explanation"
    RESEARCH_INVESTIGATION = "Research Investigation"
    COMPARATIVE_ANALYSIS = "Comparative Analysis"
    RISK_ASSESSMENT = "Risk Assessment"
    DECISION_SUPPORT = "Decision Support"
    COMPLIANCE_ASSESSMENT = "Compliance Assessment"
    DUE_DILIGENCE = "Due Diligence"
    STRATEGY_RECOMMENDATION = "Strategy Recommendation"
    HISTORICAL_ANALYSIS = "Historical Analysis"
    ROOT_CAUSE_ANALYSIS = "Root Cause Analysis"
    TREND_ANALYSIS = "Trend Analysis"
    TECHNICAL_INVESTIGATION = "Technical Investigation"
    PLANNING = "Planning"
    EVALUATION_CRITIQUE = "Evaluation / Critique"
    OPEN_EXPLORATION = "Open Exploration"
    # ── Legal-specific types (added in law-firm-grade upgrade) ────────────────
    CASE_LAW_RESEARCH = "Case Law Research"
    STATUTORY_INTERPRETATION = "Statutory Interpretation"
    REGULATORY_RESEARCH = "Regulatory Research"
    CORPORATE_ADVISORY = "Corporate Advisory"
    EMPLOYMENT_ADVISORY = "Employment Advisory"
    LITIGATION_STRATEGY = "Litigation Strategy"


# ── Phase 1: classification rules ────────────────────────────────────────────
# Each rule is (ResearchType, weight, list of regex patterns). Rules are scored
# by summing the weight of every matching pattern; the highest-scoring type wins.
# Patterns are ordered from most specific to most generic. Weights let a strong
# signal (e.g. "due diligence") beat a weaker overlapping one (e.g. "risk").

# Pattern weight tiers
_STRONG = 3.0
_MEDIUM = 2.0
_WEAK = 1.0


@dataclass(frozen=True)
class _Rule:
    research_type: ResearchType
    weight: float
    patterns: tuple[str, ...]


_RULES: tuple[_Rule, ...] = (
    # ── Legal-specific rules (checked FIRST — highest specificity) ─────────────
    # Litigation Strategy — must come before generic STRATEGY_RECOMMENDATION
    _Rule(ResearchType.LITIGATION_STRATEGY, _STRONG, (
        r"\b(litigation strategy|litigation plan|court strategy|legal strategy)\b",
        r"\b(how to (win|defend|contest|challenge|oppose|file))\b",
        r"\b(jurisdiction|limitation period|standing|locus standi|cause of action)\b",
        r"\b(pleading|plaint|written statement|vakalatnama|petition|appeal strategy)\b",
        r"\b(interim (injunction|relief|order|stay)|ex parte|ad interim)\b",
    )),
    # Case Law Research — explicit case-law / precedent focus
    _Rule(ResearchType.CASE_LAW_RESEARCH, _STRONG, (
        r"\b(case law|case laws|precedent(s)?|judgments?|leading case)\b",
        r"\b(find (cases?|judgments?|precedents?)|relevant cases?)\b",
        r"\b(supreme court (held|ruled|decided|judgment))\b",
        r"\b(high court (held|ruled|decided|judgment))\b",
        r"\b(what did .*(court|bench|tribunal) (hold|decide|rule))\b",
        r"\b(landmark (case|judgment|ruling))\b",
    )),
    # Statutory Interpretation — reading / interpreting statute text
    _Rule(ResearchType.STATUTORY_INTERPRETATION, _STRONG, (
        r"\b(interpret(ation|ing)?|meaning of (section|provision|clause))\b",
        r"\b(scope of (section|act|provision)|applicability of (act|section))\b",
        r"\b(constru(e|ing|ction) of|literal (rule|interpretation)|purposive)\b",
        r"\b(section \d+[A-Z]? (of|under) the .*(act|code|sanhita))\b",
        r"\b(does section|what does section|how is section .* interpreted)\b",
        r"\b(definition under|defined (in|under) (the|this) act)\b",
    )),
    # Regulatory Research — regulatory body requirements
    _Rule(ResearchType.REGULATORY_RESEARCH, _STRONG, (
        r"\b(sebi|rbi|irdai|mca|trai|fssai|meity|cci|dipp)\s*(regulation|circular|guideline|requirement)\b",
        r"\b(regulatory (framework|requirement|obligation|compliance|approval))\b",
        r"\b(regulatory body|regulator|regulated entit(y|ies))\b",
        r"\b(license|licence|registration|permit|approval) (from|by|under) (sebi|rbi|irdai|mca)\b",
        r"\b(notification|circular|guideline|master direction|gazette notification)\b",
    )),
    # Corporate Advisory — company law / M&A / governance.
    # NOTE: match "company law" (and specific corporate terms) rather than the bare
    # word "company" — the latter over-matched generic queries like "Should our
    # company adopt ...?" (decision support) or "...risks in acquiring a company"
    # (due diligence), stealing them from their correct research types.
    _Rule(ResearchType.CORPORATE_ADVISORY, _STRONG, (
        r"\b(company law|companies act|corporate|shareholder|director|board)\b",
        r"\b(m&a|merger|acquisition|demerger|amalgamation|restructuring)\b",
        r"\b(nclt|nclat|ibc|insolvency|corporate insolvency|resolution professional)\b",
        r"\b(listed company|unlisted|promoter|minority shareholder|related party)\b",
        r"\b(corporate governance|esop|buyback|preferential allotment|rights issue)\b",
        r"\b(articles of association|memorandum|share transfer|equity|debenture)\b",
    )),
    # Employment Advisory — labour / service law
    _Rule(ResearchType.EMPLOYMENT_ADVISORY, _STRONG, (
        r"\b(employ(ee|ment|er)|workman|labour|labor|service law)\b",
        r"\b(termination|dismissal|retrenchment|lay-?off|redundancy)\b",
        r"\b(industrial dispute(s)?|id act|factories act|posh|pf|esic|gratuity|bonus)\b",
        r"\b(non[- ]compete|non[- ]disclosure|nda|employment contract|offer letter)\b",
        r"\b(wrongful termination|unfair dismissal|reinstatement|back wages)\b",
        r"\b(employer obligation|employee right|trade union|strike|lockout)\b",
    )),
    # ── Generic rules (below legal-specific) ──────────────────────────────────
    # Due Diligence — check before Risk/Compliance (acquisition context dominates)
    _Rule(ResearchType.DUE_DILIGENCE, _STRONG, (
        r"\bdue diligence\b",
        r"\b(acquir(e|ing|ition)|takeover|buy(ing)? (out|the company)|m&a|merger)\b",
        r"\bbefore (investing|acquiring|buying|the deal)\b",
    )),
    # Comparative Analysis
    _Rule(ResearchType.COMPARATIVE_ANALYSIS, _STRONG, (
        r"\bcompare\b", r"\bcomparison\b", r"\bversus\b", r"\bvs\.?\b",
        r"\bdifference(s)? between\b", r"\bsimilarit(y|ies)\b",
        r"\b(better|worse) than\b", r"\bside[- ]by[- ]side\b",
    )),
    # Risk Assessment
    _Rule(ResearchType.RISK_ASSESSMENT, _STRONG, (
        r"\b(legal |key |potential )?risks?\b", r"\bexposure(s)?\b",
        r"\bliabilit(y|ies)\b", r"\bmitigat(e|ion)\b", r"\bthreat(s)?\b",
        r"\bwhat could go wrong\b",
    )),
    # Compliance Assessment
    _Rule(ResearchType.COMPLIANCE_ASSESSMENT, _STRONG, (
        r"\bcompliance\b", r"\bcompl(y|iant|ies)\b",
        r"\bregulatory (requirement|obligation)s?\b",
        r"\bobligations? under\b", r"\b(gdpr|dpdp|hipaa|sox|pci[- ]dss)\b.*\b(compl|require|oblig)\b",
        r"\bmeet the requirements\b",
    )),
    # Decision Support
    _Rule(ResearchType.DECISION_SUPPORT, _STRONG, (
        r"\bshould (we|i|they|our|the)\b", r"\bis it (advisable|worth|a good idea)\b",
        r"\b(recommend|advise) whether\b", r"\bwhich (option|approach|one) should\b",
        r"\bgo or no[- ]go\b",
    )),
    # Strategy Recommendation
    _Rule(ResearchType.STRATEGY_RECOMMENDATION, _STRONG, (
        r"\bstrateg(y|ic|ies)\b", r"\bbest (way|approach) to\b",
        r"\bhow (should|do) (we|i) (approach|proceed|tackle)\b",
        r"\broadmap\b", r"\bgo[- ]to[- ]market\b",
    )),
    # Root Cause Analysis — "why did X fail / go wrong"
    _Rule(ResearchType.ROOT_CAUSE_ANALYSIS, _STRONG, (
        r"\broot cause\b", r"\bwhy did .* (fail|break|crash|happen|go wrong)\b",
        r"\bwhat (went|is going) wrong\b", r"\breason(s)? (for|behind) the (failure|outage|bug)\b",
        r"\bpost[- ]?mortem\b",
    )),
    # Historical Analysis — "what caused", evolution, origins, timeline
    _Rule(ResearchType.HISTORICAL_ANALYSIS, _STRONG, (
        r"\bwhat caused\b", r"\bhistor(y|ical)\b", r"\bevolution of\b",
        r"\borigins? of\b", r"\btimeline\b", r"\bover the (years|decades|centuries)\b",
        r"\bhow did .* (come about|develop|emerge)\b",
    )),
    # Trend Analysis
    _Rule(ResearchType.TREND_ANALYSIS, _STRONG, (
        r"\btrend(s|ing)?\b", r"\bemerging\b", r"\brecent (development|change)s?\b",
        r"\bhow has .* (changed|evolved|grown)\b", r"\bcurrent (state|landscape|position)\b",
        r"\blatest\b",
    )),
    # Technical Investigation — strong dev *intent* signals
    _Rule(ResearchType.TECHNICAL_INVESTIGATION, _MEDIUM, (
        r"\b(implement|implementation|integrate|configure|deploy)\b",
        r"\b(debug|stack ?trace|troubleshoot)\b",
    )),
    # Technical Investigation — topical nouns (kept WEAK so they don't override a
    # clear decision/root-cause/comparison intent that merely mentions tech).
    _Rule(ResearchType.TECHNICAL_INVESTIGATION, _WEAK, (
        r"\barchitecture\b", r"\bmulti[- ]model\b", r"\bapi\b",
        r"\b(database|kubernetes|docker|server)\b",
        r"\b(exception|error|bug|crash|latency|performance)\b",
    )),
    # Evaluation / Critique
    _Rule(ResearchType.EVALUATION_CRITIQUE, _STRONG, (
        r"\b(evaluate|assess|critique|review|appraise)\b",
        r"\bpros and cons\b", r"\bstrengths and weaknesses\b",
        r"\bhow (good|effective|reliable) is\b",
    )),
    # Planning
    _Rule(ResearchType.PLANNING, _STRONG, (
        r"\b(create|draft|build|make) a plan\b", r"\bplan (for|to)\b",
        r"\bsteps to\b", r"\bhow to prepare\b", r"\bchecklist\b", r"\bproject plan\b",
    )),
    # Research Investigation — explicit deep research asks
    _Rule(ResearchType.RESEARCH_INVESTIGATION, _MEDIUM, (
        r"\bresearch\b", r"\binvestigate\b", r"\bsurvey\b",
        r"\bfind (judgments?|cases?|precedents?|papers?|sources?)\b",
        r"\b(analy[sz]e|study) the (law|literature|landscape)\b",
        r"\bcomprehensive (analysis|overview|study)\b", r"\bin[- ]depth\b",
    )),
    # Explanation
    _Rule(ResearchType.EXPLANATION, _MEDIUM, (
        r"\bexplain\b", r"\bhow does .* work\b", r"\bwhy does\b",
        r"\bwhat does .* mean\b", r"\bhelp me understand\b", r"\bbreak down\b",
    )),
    # Fact Lookup — short, direct factual questions
    _Rule(ResearchType.FACT_LOOKUP, _MEDIUM, (
        r"^\s*what is\b", r"^\s*define\b", r"\bdefinition of\b",
        r"^\s*who (is|was)\b", r"^\s*when (did|was|is)\b",
        r"^\s*how (many|much)\b", r"^\s*where (is|was)\b",
        r"\bwhich section\b",
    )),
    # Open Exploration — broad, unfocused
    _Rule(ResearchType.OPEN_EXPLORATION, _WEAK, (
        r"\btell me about\b", r"\boverview of\b", r"\beverything about\b",
        r"\bexplore\b", r"\bbrainstorm\b",
    )),
)


def classify_research_type(
    brief: str,
    user_query: str = "",
) -> tuple[ResearchType, float]:
    """Classify a query into a :class:`ResearchType` with a 0-100 confidence.

    Deterministic and side-effect free. The user query (raw) is weighted more
    heavily than the (LLM-rewritten) brief because the raw phrasing carries the
    strongest intent signal ("compare", "should we", "risks", ...).

    Returns ``(research_type, confidence)``. Confidence reflects how decisively
    the winning type beat the runner-up.
    """
    raw_query = (user_query or "").strip()
    raw_brief = (brief or "").strip()
    # Query phrasing is the strongest signal; brief is supporting context.
    haystack = f"{raw_query}\n{raw_query}\n{raw_brief}".lower()

    if not haystack.strip():
        return ResearchType.OPEN_EXPLORATION, 30.0

    scores: dict[ResearchType, float] = {}
    for rule in _RULES:
        matched = sum(1 for pat in rule.patterns if re.search(pat, haystack))
        if matched:
            scores[rule.research_type] = scores.get(rule.research_type, 0.0) + (
                matched * rule.weight
            )

    if not scores:
        # No signal at all — treat short queries as fact lookups, long ones as
        # open exploration / investigation.
        word_count = len(re.findall(r"\w+", raw_query or raw_brief))
        if word_count <= 8:
            return ResearchType.FACT_LOOKUP, 45.0
        return ResearchType.RESEARCH_INVESTIGATION, 45.0

    ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
    top_type, top_score = ranked[0]
    runner_up = ranked[1][1] if len(ranked) > 1 else 0.0

    # Confidence: base on absolute strength + margin over the runner-up.
    margin = top_score - runner_up
    confidence = 55.0 + min(top_score, 9.0) * 3.0 + min(margin, 6.0) * 2.5
    confidence = round(max(40.0, min(99.0, confidence)), 1)
    return top_type, confidence


# ── Phase 2: adaptive research plans ─────────────────────────────────────────
# Each entry is an ordered list of (objective, coverage_targets) tuples. These
# mirror the strategy spec: every research type gets a tailored plan instead of
# the generic search -> summarize flow.

# (objective, coverage_targets)
_PlanStep = tuple[str, list[str]]

_RESEARCH_TYPE_PLANS: dict[ResearchType, list[_PlanStep]] = {
    # ── Legal-specific type plans (law-firm-grade) ────────────────────────────
    ResearchType.CASE_LAW_RESEARCH: [
        ("Identify the governing statute(s)", ["Governing Statute", "Applicable Sections"]),
        ("Find Supreme Court landmark precedents", ["SC Landmark Cases", "Ratio Decidendi"]),
        ("Find Supreme Court recent precedents (post-2020)", ["Recent SC Authority"]),
        ("Find relevant High Court precedents", ["HC Authority", "Binding HC Cases"]),
        ("Identify the legal tests / principles from case law", ["Legal Tests", "Key Principles"]),
        ("Determine current legal position", ["Current Position", "Settled vs Unsettled"]),
    ],
    ResearchType.STATUTORY_INTERPRETATION: [
        ("Fetch the exact statutory text from India Code", ["Statutory Text", "Section Number"]),
        ("Determine scope and applicability of the provision", ["Scope", "Applicability"]),
        ("Find Supreme Court interpretive judgments", ["SC Interpretation", "Purposive Rule"]),
        ("Find High Court interpretive judgments", ["HC Interpretation"]),
        ("Identify exceptions, provisos, and saved rights", ["Exceptions", "Provisos"]),
        ("Check for amendments and current in-force status", ["Amendment Status", "Current Version"]),
    ],
    ResearchType.REGULATORY_RESEARCH: [
        ("Identify the primary regulatory body and statute", ["Regulator", "Primary Statute"]),
        ("Map all regulatory obligations and requirements", ["Obligations", "Requirements"]),
        ("Identify registration/licence requirements", ["Registration", "Licence"]),
        ("Identify penalties for non-compliance", ["Penalties", "Enforcement"]),
        ("Find relevant SEBI/RBI/IRDAI/MCA circulars", ["Regulatory Circulars", "Guidelines"]),
        ("Map risk of regulatory action", ["Regulatory Risk", "Enforcement Actions"]),
    ],
    ResearchType.CORPORATE_ADVISORY: [
        ("Identify the corporate structure and applicable statute", ["Corporate Structure", "Companies Act"]),
        ("Map relevant statutory obligations for the company/directors", ["Obligations", "Director Duties"]),
        ("Identify regulatory risks (ROC, SEBI, MCA, NCLT)", ["Regulatory Risk"]),
        ("Identify litigation exposure (NCLT/NCLAT proceedings)", ["Litigation Risk", "NCLT"]),
        ("Identify contract and governance risks", ["Contract Risk", "Governance"]),
        ("Recommend corporate governance improvements", ["Recommendation", "Governance"]),
    ],
    ResearchType.EMPLOYMENT_ADVISORY: [
        ("Identify applicable labour/employment statute(s)", ["Applicable Laws", "Statute"]),
        ("Map employer obligations (PF, ESIC, POSH, gratuity, notice)", ["Employer Obligations"]),
        ("Identify employee rights at termination", ["Termination Rights", "Severance"]),
        ("Identify industrial disputes / tribunal exposure", ["Dispute Risk", "ID Act"]),
        ("Map risk of reinstatement, back wages, or criminal liability", ["Liability Risk"]),
        ("Recommend compliant employment practices", ["Recommendation", "Best Practice"]),
    ],
    ResearchType.LITIGATION_STRATEGY: [
        ("Identify the cause of action and forum", ["Cause of Action", "Forum", "Jurisdiction"]),
        ("Identify limitation period and whether expired", ["Limitation", "Time Bar"]),
        ("Identify applicable statutes and governing case law", ["Governing Law"]),
        ("Identify litigation risks and adverse precedents", ["Litigation Risk", "Adverse Precedent"]),
        ("Map available remedies (civil, criminal, constitutional)", ["Remedies", "Relief"]),
        ("Identify interim relief options", ["Interim Relief", "Injunction"]),
        ("Produce a litigation roadmap", ["Litigation Plan", "Next Steps"]),
    ],
    # ── Generic type plans ────────────────────────────────────────────────────
    ResearchType.FACT_LOOKUP: [
        ("Find the authoritative answer", ["Answer"]),
        ("Verify the answer against a second source", ["Verification"]),
    ],
    ResearchType.EXPLANATION: [
        ("Identify the concept and its scope", ["Core Concepts"]),
        ("Explain mechanism and key components", ["Mechanism", "Examples"]),
        ("Note limitations and common misconceptions", ["Limitations"]),
    ],
    ResearchType.RESEARCH_INVESTIGATION: [
        ("Identify the sub-questions to investigate", ["Sub-questions"]),
        ("Collect evidence from multiple independent sources", ["Evidence"]),
        ("Resolve contradictions between sources", ["Contradictions"]),
        ("Synthesize findings", ["Findings", "Analysis"]),
        ("State conclusion with confidence", ["Conclusion", "Confidence"]),
    ],
    ResearchType.COMPARATIVE_ANALYSIS: [
        ("Identify the comparison dimensions", ["Comparison Dimensions"]),
        ("Gather evidence for each item being compared", ["Evidence"]),
        ("Identify similarities", ["Similarities"]),
        ("Identify differences and trade-offs", ["Differences", "Tradeoffs"]),
        ("Generate conclusion", ["Conclusion"]),
    ],
    ResearchType.RISK_ASSESSMENT: [
        ("Identify the risks", ["Risks"]),
        ("Categorize the risks", ["Risk Categories"]),
        ("Estimate impact and likelihood", ["Impact", "Likelihood"]),
        ("Generate mitigations", ["Mitigation"]),
    ],
    ResearchType.DECISION_SUPPORT: [
        ("Identify the available options", ["Options"]),
        ("Evaluate trade-offs of each option", ["Tradeoffs"]),
        ("Assess risks of each option", ["Risks"]),
        ("Generate a recommendation", ["Recommendation"]),
    ],
    ResearchType.COMPLIANCE_ASSESSMENT: [
        ("Identify applicable regulations and standards", ["Applicable Regulations"]),
        ("Map obligations and requirements", ["Obligations", "Requirements"]),
        ("Assess gaps against current state", ["Gaps"]),
        ("Recommend remediation steps", ["Remediation"]),
    ],
    ResearchType.DUE_DILIGENCE: [
        ("Define the diligence scope and target", ["Scope"]),
        ("Review legal, regulatory, and contractual posture", ["Legal Posture", "Regulatory Posture"]),
        ("Identify liabilities and red flags", ["Liabilities", "Red Flags"]),
        ("Assess material risks and mitigations", ["Material Risks", "Mitigation"]),
        ("Provide an overall diligence finding", ["Findings", "Recommendation"]),
    ],
    ResearchType.STRATEGY_RECOMMENDATION: [
        ("Clarify the objective and constraints", ["Objective", "Constraints"]),
        ("Identify viable approaches", ["Options"]),
        ("Evaluate trade-offs and risks", ["Tradeoffs", "Risks"]),
        ("Recommend a strategy with rationale", ["Recommendation", "Rationale"]),
    ],
    ResearchType.HISTORICAL_ANALYSIS: [
        ("Reconstruct the timeline of events", ["Timeline"]),
        ("Identify causes and contributing factors", ["Causes", "Contributing Factors"]),
        ("Analyze consequences and outcomes", ["Consequences"]),
        ("Summarize lessons and current relevance", ["Lessons", "Current Relevance"]),
    ],
    ResearchType.ROOT_CAUSE_ANALYSIS: [
        ("Define the problem / failure precisely", ["Problem Statement"]),
        ("Gather evidence and symptoms", ["Evidence", "Symptoms"]),
        ("Analyze candidate root causes", ["Root Causes"]),
        ("Evaluate fixes / corrective actions", ["Fixes"]),
        ("Recommend the solution and prevention", ["Recommendation", "Prevention"]),
    ],
    ResearchType.TREND_ANALYSIS: [
        ("Establish the baseline and time window", ["Baseline"]),
        ("Collect recent developments and data points", ["Recent Developments"]),
        ("Identify the direction and drivers of change", ["Trend Direction", "Drivers"]),
        ("Project implications and outlook", ["Outlook"]),
    ],
    ResearchType.TECHNICAL_INVESTIGATION: [
        ("Identify the system / problem", ["System", "Problem Statement"]),
        ("Gather documentation and implementation details", ["Documentation", "Implementation"]),
        ("Analyze root causes / constraints", ["Root Causes", "Constraints"]),
        ("Evaluate candidate fixes / options", ["Options", "Tradeoffs"]),
        ("Recommend a solution", ["Recommendation"]),
    ],
    ResearchType.PLANNING: [
        ("Define the goal and success criteria", ["Goal", "Success Criteria"]),
        ("Identify required steps and dependencies", ["Steps", "Dependencies"]),
        ("Identify risks and prerequisites", ["Risks", "Prerequisites"]),
        ("Produce an ordered, actionable plan", ["Plan", "Timeline"]),
    ],
    ResearchType.EVALUATION_CRITIQUE: [
        ("Establish evaluation criteria", ["Criteria"]),
        ("Gather evidence on the subject", ["Evidence"]),
        ("Assess strengths", ["Strengths"]),
        ("Assess weaknesses and limitations", ["Weaknesses", "Limitations"]),
        ("Deliver an overall verdict", ["Verdict"]),
    ],
    ResearchType.OPEN_EXPLORATION: [
        ("Map the key facets of the topic", ["Core Concepts", "Key Facts"]),
        ("Gather representative evidence across facets", ["Evidence"]),
        ("Surface notable angles and open questions", ["Open Questions"]),
        ("Summarize an organized overview", ["Overview"]),
    ],
}


def get_research_type_plan(research_type: ResearchType) -> list[_PlanStep]:
    """Return the ordered (objective, coverage_targets) plan for a research type."""
    return _RESEARCH_TYPE_PLANS.get(
        research_type, _RESEARCH_TYPE_PLANS[ResearchType.OPEN_EXPLORATION]
    )


# ── Phase 3: retrieval strategy ──────────────────────────────────────────────


@dataclass(frozen=True)
class RetrievalStrategy:
    """How retrieval should behave for a given research type.

    These are *hints* the retrieval loops can read to shape breadth, balance,
    and source diversity without hard-coding per-type logic in the loops.
    """

    name: str
    # Relative breadth of retrieval (number of distinct search queries to favor).
    breadth: int
    # Seek explicitly contradicting / opposing evidence (not just confirming).
    seek_opposing: bool = False
    # Require several independent sources before synthesizing.
    multi_source: bool = False
    # Prefer a single highest-confidence source (fast path for fact lookups).
    single_best: bool = False
    # Extra query suffixes appended to broaden retrieval toward the type's needs.
    query_augmentations: tuple[str, ...] = field(default_factory=tuple)
    description: str = ""


_RETRIEVAL_STRATEGIES: dict[ResearchType, RetrievalStrategy] = {
    # ── Legal-specific retrieval strategies ──────────────────────────────────
    ResearchType.CASE_LAW_RESEARCH: RetrievalStrategy(
        "case_law", breadth=5, multi_source=True,
        query_augmentations=("supreme court", "high court", "landmark", "recent 2023 2024", "ratio decidendi"),
        description="Fetch statute text + SC landmark + SC recent + HC judgments.",
    ),
    ResearchType.STATUTORY_INTERPRETATION: RetrievalStrategy(
        "statutory", breadth=3, multi_source=True,
        query_augmentations=("indiacode.nic.in", "section text", "interpretation", "amendment"),
        description="Fetch exact statute text first; then SC/HC interpretation judgments.",
    ),
    ResearchType.REGULATORY_RESEARCH: RetrievalStrategy(
        "regulatory", breadth=4, multi_source=True,
        query_augmentations=("SEBI circular", "RBI master direction", "regulation", "penalty", "compliance"),
        description="Fetch regulatory circulars, statutory text, and enforcement orders.",
    ),
    ResearchType.CORPORATE_ADVISORY: RetrievalStrategy(
        "corporate", breadth=5, multi_source=True, seek_opposing=True,
        query_augmentations=("Companies Act", "NCLT", "director liability", "governance", "MCA"),
        description="Fetch Companies Act provisions + NCLT/SC judgments + regulatory guidance.",
    ),
    ResearchType.EMPLOYMENT_ADVISORY: RetrievalStrategy(
        "employment", breadth=5, multi_source=True,
        query_augmentations=("Industrial Disputes Act", "labour law", "SC judgment", "termination", "workman"),
        description="Fetch ID Act + SC labour law judgments + HC employment decisions.",
    ),
    ResearchType.LITIGATION_STRATEGY: RetrievalStrategy(
        "litigation", breadth=5, multi_source=True, seek_opposing=True,
        query_augmentations=("limitation", "jurisdiction", "adverse precedent", "interim relief", "procedural"),
        description="Fetch cause-of-action statutes + limitation + jurisdiction + adverse precedent.",
    ),
    # ── Generic strategies (existing) ────────────────────────────────────────
    ResearchType.FACT_LOOKUP: RetrievalStrategy(
        "fact_lookup", breadth=1, single_best=True,
        description="Retrieve the single highest-confidence authoritative source.",
    ),
    ResearchType.EXPLANATION: RetrievalStrategy(
        "explanation", breadth=2,
        query_augmentations=("overview", "how it works", "key principles"),
        description="Retrieve explanatory/authoritative sources covering the concept.",
    ),
    ResearchType.RESEARCH_INVESTIGATION: RetrievalStrategy(
        "investigation", breadth=4, multi_source=True, seek_opposing=True,
        query_augmentations=("latest", "criticism", "supreme court", "high court"),
        description="Retrieve multiple independent sources and seek contradictory evidence.",
    ),
    ResearchType.COMPARATIVE_ANALYSIS: RetrievalStrategy(
        "comparative", breadth=4, multi_source=True,
        query_augmentations=("differences", "similarities", "comparison", "advantages disadvantages"),
        description="Retrieve sources for every item being compared (both sides).",
    ),
    ResearchType.RISK_ASSESSMENT: RetrievalStrategy(
        "risk", breadth=4, multi_source=True,
        query_augmentations=("risks", "penalties", "liability", "incidents", "mitigation"),
        description="Retrieve regulations, obligations, incidents, and known risks.",
    ),
    ResearchType.DECISION_SUPPORT: RetrievalStrategy(
        "decision", breadth=4, multi_source=True, seek_opposing=True,
        query_augmentations=("pros and cons", "alternatives", "cost", "outcomes"),
        description="Retrieve alternatives, trade-offs, costs, and outcomes.",
    ),
    ResearchType.COMPLIANCE_ASSESSMENT: RetrievalStrategy(
        "compliance", breadth=4, multi_source=True,
        query_augmentations=("regulation", "requirements", "obligations", "penalties", "standard"),
        description="Retrieve regulations, standards, and compliance obligations.",
    ),
    ResearchType.DUE_DILIGENCE: RetrievalStrategy(
        "due_diligence", breadth=5, multi_source=True, seek_opposing=True,
        query_augmentations=("liabilities", "litigation", "regulatory", "red flags", "compliance"),
        description="Retrieve liabilities, litigation, regulatory posture, and red flags.",
    ),
    ResearchType.STRATEGY_RECOMMENDATION: RetrievalStrategy(
        "strategy", breadth=4, multi_source=True, seek_opposing=True,
        query_augmentations=("best practices", "alternatives", "trade-offs", "case studies"),
        description="Retrieve options, trade-offs, and precedents/case studies.",
    ),
    ResearchType.HISTORICAL_ANALYSIS: RetrievalStrategy(
        "historical", breadth=4, multi_source=True,
        query_augmentations=("timeline", "causes", "history", "background", "aftermath"),
        description="Retrieve chronological sources, causes, and consequences.",
    ),
    ResearchType.ROOT_CAUSE_ANALYSIS: RetrievalStrategy(
        "root_cause", breadth=4, multi_source=True, seek_opposing=True,
        query_augmentations=("root cause", "post mortem", "why failed", "contributing factors", "fix"),
        description="Retrieve symptoms, candidate causes, and known fixes.",
    ),
    ResearchType.TREND_ANALYSIS: RetrievalStrategy(
        "trend", breadth=4, multi_source=True,
        query_augmentations=("trend", "2024", "2025", "recent", "forecast", "growth"),
        description="Retrieve recent and time-series sources to establish direction.",
    ),
    ResearchType.TECHNICAL_INVESTIGATION: RetrievalStrategy(
        "technical", breadth=4, multi_source=True,
        query_augmentations=("documentation", "implementation", "error", "best practices", "benchmark"),
        description="Retrieve docs, implementation details, errors, and known solutions.",
    ),
    ResearchType.PLANNING: RetrievalStrategy(
        "planning", breadth=3, multi_source=True,
        query_augmentations=("checklist", "steps", "requirements", "timeline"),
        description="Retrieve procedures, checklists, and prerequisites.",
    ),
    ResearchType.EVALUATION_CRITIQUE: RetrievalStrategy(
        "evaluation", breadth=4, multi_source=True, seek_opposing=True,
        query_augmentations=("review", "criticism", "limitations", "benchmark", "pros and cons"),
        description="Retrieve balanced evidence including critical viewpoints.",
    ),
    ResearchType.OPEN_EXPLORATION: RetrievalStrategy(
        "open", breadth=3, multi_source=True,
        query_augmentations=("overview", "key aspects", "background"),
        description="Retrieve a representative spread across the topic's facets.",
    ),
}


def get_retrieval_strategy(research_type: ResearchType) -> RetrievalStrategy:
    """Return the retrieval strategy hints for a research type."""
    return _RETRIEVAL_STRATEGIES.get(
        research_type, _RETRIEVAL_STRATEGIES[ResearchType.OPEN_EXPLORATION]
    )


def expand_queries_for_type(
    base_query: str,
    research_type: ResearchType,
    *,
    limit: int = 4,
) -> list[str]:
    """Build type-aware search queries from a base query (Phase 3).

    Appends the research type's augmentation terms so retrieval pulls the kinds
    of sources the synthesis will need (e.g. "differences" for comparisons,
    "mitigation" for risk). Returns at most ``limit`` queries.
    """
    base = (base_query or "").strip()
    if not base:
        return []
    strategy = get_retrieval_strategy(research_type)
    queries: list[str] = []
    for aug in strategy.query_augmentations:
        queries.append(f"{base} {aug}")
        if len(queries) >= limit:
            break
    return queries


# ── Phase 4: coverage requirements ───────────────────────────────────────────


def required_coverage_dimensions(research_type: ResearchType) -> list[str]:
    """Return the coverage dimensions a complete answer of this type must hit.

    Derived from the plan's coverage targets, de-duplicated and order-preserved.
    These are fed to the coverage checker so an answer is only "complete" when
    the type-critical dimensions are actually present in the evidence.
    """
    seen: set[str] = set()
    dims: list[str] = []
    for _objective, targets in get_research_type_plan(research_type):
        for target in targets:
            key = target.lower()
            if key not in seen:
                seen.add(key)
                dims.append(target)
    return dims


# ── Phase 7: synthesis guidance ──────────────────────────────────────────────
# Injected into the answer/report writer prompt so the *structure* of the
# synthesis matches the research type (not a one-size-fits-all summary).

_SYNTHESIS_GUIDANCE: dict[ResearchType, str] = {
    # ── Legal-specific synthesis guidance ────────────────────────────────────
    ResearchType.CASE_LAW_RESEARCH: (
        "Structure the memo using IRAC for each legal issue. For each issue: "
        "(1) state the governing statute; (2) cite the highest-authority SC precedent "
        "with ratio decidendi; (3) cite relevant HC judgments; (4) identify the current "
        "settled position or flag if conflicting. Use the authority hierarchy: "
        "Constitution Bench > Larger Bench SC > SC 2-judge > HC. End with "
        "Current Legal Position summarising settled principles and open questions."
    ),
    ResearchType.STATUTORY_INTERPRETATION: (
        "Lead with the verbatim statutory text fetched from India Code. Then: "
        "(1) literal meaning; (2) purposive/contextual interpretation per SC judgments; "
        "(3) exceptions and provisos; (4) amendment history affecting interpretation; "
        "(5) current enforcement / judicial trend. Cite every section number only from "
        "fetched India Code pages — never from memory."
    ),
    ResearchType.REGULATORY_RESEARCH: (
        "Organise by regulatory obligation: for each obligation, state (a) the exact "
        "regulatory provision or circular with [Label:n]; (b) who the obligation binds; "
        "(c) the deadline / frequency; (d) consequence of breach (penalty / enforcement). "
        "Include a Compliance Roadmap. End with a Risk Assessment table: "
        "Risk | Severity | Likelihood | Mitigation."
    ),
    ResearchType.CORPORATE_ADVISORY: (
        "Organise by corporate law dimension: (1) statutory obligations (Companies Act / "
        "SEBI / MCA); (2) director liability; (3) governance requirements; "
        "(4) NCLT/NCLAT exposure; (5) M&A / restructuring considerations. "
        "Include a Risk Assessment table for each dimension. End with "
        "recommended corporate governance actions and Current Legal Position."
    ),
    ResearchType.EMPLOYMENT_ADVISORY: (
        "Identify the applicable employment statute(s) first. Then: (1) employer's "
        "obligations (statutory dues, conduct rules, POSH); (2) termination / retrenchment "
        "procedure; (3) employee's remedies (Labour Court, HC writ, criminal complaint); "
        "(4) risk assessment: reinstatement exposure, back wages, criminal liability. "
        "End with a practical compliance roadmap and Current Legal Position."
    ),
    ResearchType.LITIGATION_STRATEGY: (
        "Structure as a litigation roadmap: (1) Cause of Action — identify every legal "
        "basis with [Label:n]; (2) Forum / Jurisdiction — identify the correct court and "
        "why; (3) Limitation — is the claim in time? (4) Governing Law — SC/HC authority; "
        "(5) Litigation Risks — adverse precedents, jurisdictional challenges, enforcement; "
        "(6) Available Remedies — primary + alternative; (7) Interim Relief — basis and "
        "strategy; (8) Action Plan — numbered steps with forum and timeline."
    ),
    # ── Generic synthesis guidance (existing) ────────────────────────────────
    ResearchType.FACT_LOOKUP: (
        "Give the direct factual answer first in one or two sentences, then cite "
        "the authoritative source. Do not pad with unrelated context."
    ),
    ResearchType.EXPLANATION: (
        "Explain the concept clearly: what it is, how it works, and a concrete "
        "example. Call out common misconceptions and limitations."
    ),
    ResearchType.RESEARCH_INVESTIGATION: (
        "Synthesize across the independent sources. Present findings, surface and "
        "resolve any contradictions, and end with a conclusion plus an explicit "
        "confidence level."
    ),
    ResearchType.COMPARATIVE_ANALYSIS: (
        "Structure the answer as a comparison: state the comparison dimensions, "
        "then cover Similarities, Differences, and Trade-offs (a side-by-side "
        "table is ideal), and finish with a Conclusion."
    ),
    ResearchType.RISK_ASSESSMENT: (
        "Structure the answer around risks: enumerate and categorize the Risks, "
        "estimate Impact and Likelihood for each, and propose concrete "
        "Mitigations."
    ),
    ResearchType.DECISION_SUPPORT: (
        "Lay out the Options, evaluate Trade-offs and Risks of each, then give a "
        "clear Recommendation with justification."
    ),
    ResearchType.COMPLIANCE_ASSESSMENT: (
        "Identify the applicable Regulations/Standards, map the Obligations and "
        "Requirements, highlight Gaps against the current state, and recommend "
        "Remediation."
    ),
    ResearchType.DUE_DILIGENCE: (
        "Report the diligence Scope, the Legal/Regulatory posture, identified "
        "Liabilities and Red Flags, Material Risks with Mitigations, and an "
        "overall Finding/Recommendation."
    ),
    ResearchType.STRATEGY_RECOMMENDATION: (
        "State the Objective and Constraints, lay out the viable Options with "
        "Trade-offs and Risks, then give a recommended Strategy with Rationale."
    ),
    ResearchType.HISTORICAL_ANALYSIS: (
        "Reconstruct the Timeline, analyze Causes and Contributing Factors, "
        "describe Consequences, and close with Lessons / current relevance."
    ),
    ResearchType.ROOT_CAUSE_ANALYSIS: (
        "State the Problem precisely, present the Evidence/Symptoms, analyze the "
        "Root Cause(s), evaluate Fixes, and recommend a Solution with Prevention."
    ),
    ResearchType.TREND_ANALYSIS: (
        "Establish the Baseline, present Recent Developments, identify the Trend "
        "Direction and its Drivers, and give an Outlook."
    ),
    ResearchType.TECHNICAL_INVESTIGATION: (
        "Describe the System/Problem, the relevant Implementation details, the "
        "Root Cause(s)/constraints, candidate Options with trade-offs, and a "
        "recommended Solution."
    ),
    ResearchType.PLANNING: (
        "Define the Goal and Success Criteria, then produce an ordered, "
        "actionable Plan with Steps, Dependencies, Prerequisites, and Risks."
    ),
    ResearchType.EVALUATION_CRITIQUE: (
        "State the evaluation Criteria, assess Strengths and Weaknesses against "
        "evidence, and deliver an overall Verdict."
    ),
    ResearchType.OPEN_EXPLORATION: (
        "Provide an organized overview across the topic's main facets, with key "
        "facts and notable open questions. Avoid forcing a single narrow answer."
    ),
}


def synthesis_guidance(research_type: ResearchType) -> str:
    """Return writer guidance describing how to structure this type's answer."""
    return _SYNTHESIS_GUIDANCE.get(
        research_type, _SYNTHESIS_GUIDANCE[ResearchType.OPEN_EXPLORATION]
    )


def coerce_research_type(value: object) -> ResearchType:
    """Best-effort convert a stored string/enum back into a ResearchType."""
    if isinstance(value, ResearchType):
        return value
    if isinstance(value, str):
        for rt in ResearchType:
            if value == rt.value or value == rt.name:
                return rt
    return ResearchType.OPEN_EXPLORATION
