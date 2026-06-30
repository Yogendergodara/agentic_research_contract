from enum import Enum


class UserIntent(Enum):
    """All possible user intents."""

    # Direct LLM responses
    GENERAL_LEGAL_INFO = "general_legal_info"
    DEFINITION_LOOKUP = "definition_lookup"
    LEGAL_CONCEPT = "legal_concept"
    FAQ = "faq"

    # Research agent
    LEGAL_RESEARCH = "legal_research"
    CASE_LAW_SEARCH = "case_law_search"
    STATUTE_INTERPRETATION = "statute_interpretation"
    PRECEDENT_SEARCH = "precedent_search"

    # Contract review agent
    CONTRACT_REVIEW = "contract_review"
    CONTRACT_ANALYSIS = "contract_analysis"
    CONTRACT_COMPARISON = "contract_comparison"
    CLAUSE_EXTRACTION = "clause_extraction"

    # Case preparation agent
    CASE_PREPARATION = "case_preparation"
    ARGUMENT_BUILDING = "argument_building"
    EVIDENCE_ANALYSIS = "evidence_analysis"
    STRATEGY_DEVELOPMENT = "strategy_development"
    WITNESS_PREP = "witness_prep"

    # Document processing
    DOC_PARSING = "doc_parsing"
    DOC_SUMMARIZATION = "doc_summarization"
    DOC_TRANSLATION = "doc_translation"

    # Drafting
    PLEADING_DRAFT = "pleading_draft"
    MEMO_DRAFT = "memo_draft"
    LETTER_DRAFT = "letter_draft"

    # Conflict check
    CONFLICT_CHECK = "conflict_check"

    # Unknown
    UNCLEAR = "unclear"
    OUT_OF_SCOPE = "out_of_scope"


class RoutingDecision(Enum):
    """Where to route after intent classification."""

    DIRECT_LLM = "direct_llm"
    RESEARCH_AGENT = "research_agent"
    CONTRACT_REVIEW_AGENT = "contract_review_agent"
    CASE_PREPARATION_AGENT = "case_preparation_agent"
    DRAFTING_AGENT = "drafting_agent"
    DOC_PARSING_AGENT = "doc_parsing_agent"
    CONFLICT_CHECK = "conflict_check"
    CLARIFY_USER = "clarify"
    OUT_OF_SCOPE = "out_of_scope"
