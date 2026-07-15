
"""State Definitions and Pydantic Schemas for Research Scoping.

This defines the state objects and structured schemas used for
the research agent scoping workflow, including researcher state management and output schemas.
"""

from langchain_core.messages import BaseMessage
from langgraph.graph import MessagesState
from langgraph.graph.message import add_messages
from pydantic import BaseModel, Field
from typing_extensions import Annotated, List, Literal, Optional, Sequence

from deep_research_from_scratch.source_registry import RetrievedSource, merge_retrieved_sources
from deep_research_from_scratch.validation.models import (
    ApplicableLaws,
    EvidenceSnippet,
    ResearchFailure,
    ResearchPlan,
    ResearchQualityMetrics,
    ResolvedEntity,
    SourceValidation,
    ValidatedClaim,
)

# Sentinel token: when present in a reducer update, prior list contents are discarded.
NOTES_CLEAR_SENTINEL = "__CLEAR_NOTES__"


def merge_clearable_notes(
    left: list[str] | None,
    right: list[str] | None,
) -> list[str]:
    """Like operator.add, but ``NOTES_CLEAR_SENTINEL`` resets the accumulated list."""
    left = list(left or [])
    right = list(right or [])
    if NOTES_CLEAR_SENTINEL in right:
        return [item for item in right if item != NOTES_CLEAR_SENTINEL]
    return left + right


# ===== STATE DEFINITIONS =====

class AgentInputState(MessagesState):
    """Input state for the full agent - only contains messages from user input."""
    pass

class AgentState(MessagesState):
    """Main state for the full multi-agent research system.

    Extends MessagesState with additional fields for research coordination.
    Note: Some fields are duplicated across different state classes for proper
    state management between subgraphs and the main workflow.
    """

    # Research brief generated from user conversation history
    research_brief: str | None
    # Search queries pre-planned concurrently with brief generation (normal mode)
    planned_search_queries: list[str]
    # Messages exchanged with the supervisor agent for coordination
    supervisor_messages: Annotated[Sequence[BaseMessage], add_messages]
    # Raw unprocessed research notes collected during the research phase
    raw_notes: Annotated[list[str], merge_clearable_notes] = []
    # Processed and structured notes ready for report generation
    notes: Annotated[list[str], merge_clearable_notes] = []
    # Final formatted research report
    final_report: str
    # Result of the report verification gate (anti-hallucination reviewer)
    verification: Optional["VerificationResult"]
    # How many times the report has been verified (bounds the revise loop)
    verification_retries: int = 0
    # Structured sources fetched during research (for verification + API)
    retrieved_sources: Annotated[list[RetrievedSource], merge_retrieved_sources] = []
    # Research directions suggested to user before research starts (transient, one-turn)
    research_directions: list[str] = []
    # Number of retrieval rounds (search+fetch cycles) that ran; populated by researcher nodes.
    retrieval_round_count: int = 0
    # Validation pipeline outputs
    source_validations: list[SourceValidation] = []
    evidence_pack: list[EvidenceSnippet] = []
    validated_claims: list[ValidatedClaim] = []
    research_metrics: ResearchQualityMetrics | None = None
    coverage_gap_queries: list[str] = []
    gap_research_retries: int = 0
    # Adaptive research-type classification (Phase 1-4 of adaptive research)
    research_type: str = ""
    research_type_confidence: float = 0.0
    # Coverage dimensions the answer must hit for this research type (Phase 4)
    research_coverage_targets: list[str] = []
    # Retrieval strategy hints derived from the research type (Phase 3)
    retrieval_strategy: dict = {}
    # Production correctness layers
    resolved_entity: ResolvedEntity | None = None
    research_plan: ResearchPlan | None = None
    applicable_laws: ApplicableLaws | None = None
    alignment_rejected_count: int = 0
    retrieval_recovery_retries: int = 0
    recovery_search_queries: list[str] = []
    research_failure: ResearchFailure | None = None
    case_scope_key: str = ""
    # Query routing (latency budget + model role selection)
    query_class: str = ""
    query_route_confidence: float = 0.0
    latency_budget: str = ""
    answer_model_role: str = ""
    is_statute_fastpath: bool = False
    query_route_details: dict = {}
    early_verification: dict = {}
    # Retrieval intensity: 1=no search, 2=targeted, 3=full pipeline
    retrieval_mode: int = 3
    # Per-turn sources and findings — replaced each brief write (no reducer)
    turn_retrieved_sources: list[RetrievedSource] = []
    turn_notes: str = ""
    # Active output persona carried across turns (judge, lawyer, layperson, etc.)
    active_persona: str = ""
    # Track A — session isolation
    # Set on greeting / explicit topic-change; consumed on the next substantive turn.
    reset_pending: bool = False
    # True for this turn when prior conversation/memory must NOT drive generation.
    isolate_turn: bool = False
    # TOPIC_LOCK extracted from the current user message only.
    topic_lock: str = ""

# ===== STRUCTURED OUTPUT SCHEMAS =====

class SuggestDirections(BaseModel):
    """Schema for the pre-research direction selection / clarification gate."""

    action: Literal["suggest_directions", "ask_clarification", "proceed", "direct_response"] = Field(
        description=(
            "direct_response: greeting, meta, or off-topic — reply directly without research. "
            "suggest_directions: present 3–4 research angles as clickable options. "
            "ask_clarification: ask ONE focused fact question (e.g. offence date, jurisdiction). "
            "proceed: start research immediately."
        )
    )
    research_directions: list[str] = Field(
        default_factory=list,
        description="3–4 concrete research angles when action == suggest_directions. Empty otherwise.",
    )
    direction_context: str = Field(
        default="",
        description="Preamble shown above direction options, e.g. 'I can research this from these angles:'",
    )
    clarification_question: str = Field(
        default="",
        description="ONE focused question when action == ask_clarification. Empty otherwise.",
    )
    verification: str = Field(
        default="",
        description="Brief acknowledgement when action == proceed. Empty otherwise.",
    )
    direct_response: str = Field(
        default="",
        description="Friendly reply when action == direct_response. Empty otherwise.",
    )
    persona: str = Field(
        default="",
        description=(
            "Detected persona trigger from the user's message or conversation. "
            "One of: judge | lawyer | layperson | law_student | regulator | '' (empty if none)."
        ),
    )

class ResearchQuestion(BaseModel):
    """Schema for structured research brief generation."""

    research_brief: str = Field(
        description="A research question that will be used to guide the research.",
    )


class VerificationResult(BaseModel):
    """Result of the report verification gate.

    Merges a deterministic citation/structure check with an LLM grounding
    review. Stored in ``AgentState.verification`` and used to decide whether to
    ship the memo, revise it, or ship it with visible caveats.
    """

    passed: bool = Field(
        description="True only if the memo is fully grounded and well-formed."
    )
    confidence: Literal["high", "medium", "low"] = Field(
        default="medium",
        description="Reviewer confidence in this assessment.",
    )
    fabricated_or_unverified_citations: List[str] = Field(
        default_factory=list,
        description="Case citations in the memo that do not appear in the Findings.",
    )
    unsupported_claims: List[str] = Field(
        default_factory=list,
        description="Legal propositions in the memo not supported by the Findings.",
    )
    overstated_holdings: List[str] = Field(
        default_factory=list,
        description="Holdings stretched beyond what the cited authority actually decided.",
    )
    law_currency_issues: List[str] = Field(
        default_factory=list,
        description="Old-vs-new law errors (IPC/CrPC/Evidence Act vs BNS/BNSS/BSA by date).",
    )
    missing_sections: List[str] = Field(
        default_factory=list,
        description="Required IRAC memorandum sections that are absent.",
    )
    disclaimer_present: bool = Field(
        default=True,
        description="Whether the required AI-assistance disclaimer is present.",
    )
    required_fixes: str = Field(
        default="",
        description="Actionable, specific instructions the writer must apply on revision.",
    )
    overall_assessment: str = Field(
        default="",
        description="Short narrative summary of the review.",
    )
    metrics: ResearchQualityMetrics | None = Field(
        default=None,
        description="Aggregate quality metrics from the validation pipeline.",
    )
