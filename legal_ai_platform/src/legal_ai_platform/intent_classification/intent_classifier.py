"""Intent classification for routing user queries."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

from legal_ai_platform.intent_classification.constants import (
    KEYWORD_CONFIDENCE_THRESHOLD,
    LLM_CONFIDENCE_THRESHOLD,
)
from legal_ai_platform.intent_classification.enums import UserIntent
from legal_ai_platform.intent_classification.llm_client import LlmClient
from legal_ai_platform.intent_classification.reference_terms import REFERENCE_TERMS as _REFERENCE_TERMS

_DIRECT_LLM_INTENTS = frozenset(
    {
        UserIntent.GENERAL_LEGAL_INFO,
        UserIntent.DEFINITION_LOOKUP,
        UserIntent.LEGAL_CONCEPT,
        UserIntent.FAQ,
    }
)

_UPLOAD_INTENTS = frozenset(
    {
        UserIntent.CONTRACT_REVIEW,
        UserIntent.CASE_PREPARATION,
        UserIntent.DOC_PARSING,
    }
)

# Openers that signal a purely informational question ("tell me about the X
# case"). When one of these leads the query and no file is attached, an
# upload-required intent is almost always a misclassification, so we route to
# legal research instead of asking the user to upload documents.
_INFORMATIONAL_OPENERS: tuple[str, ...] = (
    "tell me about",
    "tell me",
    "what is",
    "what are",
    "what was",
    "what happened",
    "what will",
    "what would",
    "what should i",
    "what should we",
    "what do i do",
    "what do we do",
    "what can i",
    "what can we",
    "who is",
    "who was",
    "explain",
    "give me details",
    "i want to know",
    "i want to learn",
    "know about",
    "details about",
    "information about",
    "describe",
    "how do i",
    "how do we",
    "how should i",
    "how should we",
    "i received",
    "we received",
    "i got a",
    "we got a",
    "is it legal",
    "is that legal",
    "is this legal",
    "what are our",
    "what are my",
    "what are the",
)

_WEB_RETRIEVAL_INTENTS = frozenset(
    {
        UserIntent.LEGAL_RESEARCH,
        UserIntent.CASE_LAW_SEARCH,
        UserIntent.PRECEDENT_SEARCH,
    }
)

# Small-talk detection lives in the shared smalltalk module so the context
# manager and routing engine apply the exact same definition. Re-exported here
# under the original names for backward compatibility (tests import these).
from legal_ai_platform.intent_classification.smalltalk import (  # noqa: E402
    SMALLTALK_PHRASES as _SMALLTALK_PHRASES,
    is_smalltalk as _is_smalltalk,
)
from legal_ai_platform.intent_classification.meta_questions import (  # noqa: E402
    is_meta_question as _is_meta_question,
)

# Frontend mode dropdown → preferred intent when keyword scores tie
_UI_MODE_HINT_INTENTS: dict[str, UserIntent] = {
    "research": UserIntent.LEGAL_RESEARCH,
    "draft": UserIntent.PLEADING_DRAFT,
    "drafting": UserIntent.PLEADING_DRAFT,
    "review": UserIntent.CONTRACT_REVIEW,
    "due diligence": UserIntent.CONTRACT_REVIEW,
    "compliance": UserIntent.LEGAL_RESEARCH,
    "litigation": UserIntent.CASE_PREPARATION,
    "summary": UserIntent.DOC_PARSING,
    "property": UserIntent.LEGAL_RESEARCH,
    "ip": UserIntent.LEGAL_RESEARCH,
}


@dataclass
class IntentResult:
    """Output of intent classifier."""

    primary_intent: UserIntent
    secondary_intents: list[UserIntent]
    confidence: float
    reasoning: str
    requires_upload: bool
    requires_web_retrieval: bool
    agent_required: UserIntent | None


class IntentClassifier:
    """Classifies user query into one of 20+ intents."""

    def __init__(self, llm_client: LlmClient | None) -> None:
        self.llm = llm_client
        self.keywords = self._build_keyword_index()

    async def classify(
        self,
        query: str,
        tenant_context: dict[str, Any] | None = None,
        conversation_history: list[dict[str, str]] | None = None,
    ) -> IntentResult:
        """Classify query into intent using keyword fast path then LLM fallback.

        When conversation_history is provided and the query contains reference
        terms ("this", "continue", "what else", etc.), the keyword fast path is
        skipped so the LLM can use history context for accurate classification.
        """
        ctx = tenant_context or {}
        ui_mode = ctx.get("ui_mode")
        history = conversation_history or []

        # Greetings / small talk short-circuit: respond conversationally via the
        # direct-LLM path instead of fabricating a legal answer.
        if _is_smalltalk(query):
            return IntentResult(
                primary_intent=UserIntent.GENERAL_LEGAL_INFO,
                secondary_intents=[],
                confidence=0.99,
                reasoning="Greeting or small talk — no legal query",
                requires_upload=False,
                requires_web_retrieval=False,
                agent_required=None,
            )

        # Meta-question about the assistant itself (its routing/process/model),
        # not a substantive legal question — respond directly, never route to
        # research/review/summary. Must run before keyword/LLM classification
        # since those default ambiguous or legal-flavored queries to research.
        if _is_meta_question(query):
            return IntentResult(
                primary_intent=UserIntent.GENERAL_LEGAL_INFO,
                secondary_intents=[],
                confidence=0.95,
                reasoning="Meta-question about the assistant's own process",
                requires_upload=False,
                requires_web_retrieval=False,
                agent_required=None,
            )

        has_reference = self._detect_reference_terms(query)
        force_llm = has_reference and bool(history)

        has_file = bool(ctx.get("uploaded_file"))

        # Attached file + summarize/parse language → DOC_PARSING immediately.
        if has_file and _looks_like_summarization_request(
            query, has_file=True, has_history=bool(history), ui_mode=ui_mode
        ):
            return IntentResult(
                primary_intent=UserIntent.DOC_PARSING,
                secondary_intents=[],
                confidence=0.95,
                reasoning="Uploaded file with summarize/parse request → DOC_PARSING",
                requires_upload=True,
                requires_web_retrieval=False,
                agent_required=UserIntent.DOC_PARSING,
            )

        # Attached file + contract/policy review language → CONTRACT_REVIEW.
        # Must beat LLM/keyword drift that maps "compliance" / "knowledge base
        # policies" onto LEGAL_RESEARCH (which then skips the review lane).
        if has_file and _looks_like_contract_review_request(query):
            return IntentResult(
                primary_intent=UserIntent.CONTRACT_REVIEW,
                secondary_intents=[],
                confidence=0.95,
                reasoning="Uploaded file with contract/policy review request → CONTRACT_REVIEW",
                requires_upload=True,
                requires_web_retrieval=False,
                agent_required=UserIntent.CONTRACT_REVIEW,
            )

        # Chat-only summary (no file): conversation history + summarize language.
        if (
            not has_file
            and history
            and _looks_like_summarization_request(
                query, has_file=False, has_history=True, ui_mode=ui_mode
            )
            and not _looks_like_topic_research_summary(query)
        ):
            return IntentResult(
                primary_intent=UserIntent.DOC_SUMMARIZATION,
                secondary_intents=[],
                confidence=0.92,
                reasoning="Chat/conversation summary request → DOC_SUMMARIZATION",
                requires_upload=False,
                requires_web_retrieval=False,
                agent_required=UserIntent.DOC_SUMMARIZATION,
            )

        keyword_result = None
        if not force_llm:
            keyword_result = self._keyword_match(query, ui_mode=ui_mode)
            # Safety net: an informational question ("tell me about the X case")
            # with no attached file is a research request. It must never be routed
            # to an upload-required intent (which yields "Please upload your
            # documents"), and should default to research even when no keyword
            # matched and the LLM is unavailable.
            if (
                not has_file
                and _looks_informational(query)
                and (
                    keyword_result is None
                    or keyword_result.primary_intent in _UPLOAD_INTENTS
                    or keyword_result.confidence <= KEYWORD_CONFIDENCE_THRESHOLD
                )
            ):
                return _research_intent_result(
                    "Informational query routed to legal research"
                )
            if keyword_result and keyword_result.confidence > KEYWORD_CONFIDENCE_THRESHOLD:
                return keyword_result

        if self.llm is None:
            if keyword_result:
                return keyword_result
            # If we have history and a reference but no LLM, fall back to
            # the most recent classifiable intent from history
            if force_llm:
                fallback = self._intent_from_history(history)
                if fallback:
                    return fallback
            return IntentResult(
                primary_intent=UserIntent.UNCLEAR,
                secondary_intents=[],
                confidence=0.0,
                reasoning="No keyword match and LLM unavailable",
                requires_upload=False,
                requires_web_retrieval=False,
                agent_required=None,
            )

        llm_result = await self._llm_classify(query, tenant_context, history)
        merged = self._merge_results(keyword_result, llm_result)

        # If merge still returns UNCLEAR but we have history context, try to
        # recover the intent from the most recent conversation turn
        if merged.primary_intent == UserIntent.UNCLEAR and history:
            history_fallback = self._intent_from_history(history)
            if history_fallback:
                return history_fallback

        # Final safety net: a substantive question that we still can't classify
        # is far more useful routed to legal research than answered with
        # "Intent: UNCLEAR". Out-of-scope (non-legal) results are left as-is.
        if (
            merged.primary_intent == UserIntent.UNCLEAR
            and len(query.split()) >= 3
        ):
            return IntentResult(
                primary_intent=UserIntent.LEGAL_RESEARCH,
                secondary_intents=[],
                confidence=0.50,
                reasoning="Ambiguous query defaulted to legal research",
                requires_upload=False,
                requires_web_retrieval=True,
                agent_required=UserIntent.LEGAL_RESEARCH,
            )

        # Follow-up safety net: if we're continuing an advisory conversation, a
        # requires_upload result is almost certainly a mis-routing. Override it
        # so the user gets a research answer, not an upload prompt.
        if (
            ctx.get("is_follow_up")
            and merged.requires_upload
            and _prior_history_is_advisory(history)
        ):
            return _research_intent_result(
                "Follow-up in advisory thread — upload gate overridden"
            )

        return merged

    def _build_keyword_index(self) -> dict[UserIntent, list[str]]:
        """Build keyword → intent mapping."""
        return {
            UserIntent.GENERAL_LEGAL_INFO: [
                "what is",
                "explain",
                "meaning",
                "concept",
                "principle",
            ],
            UserIntent.DEFINITION_LOOKUP: [
                "define",
                "definition",
                "what does",
                "term",
                "section",
            ],
            UserIntent.LEGAL_RESEARCH: [
                "research",
                "find",
                "search",
                "punishment",
                "penalty",
                "precedent",
                "case law",
                "judgment",
                "supreme court",
            ],
            # Contract-specific signals. Generic "risk"/"terms"/"send" removed —
            # they appear in research questions and caused false upload prompts.
            UserIntent.CONTRACT_REVIEW: [
                "review",
                "contract",
                "agreement",
                "nda",
                "msa",
                "clause",
                "vendor",
                "attached",
                "uploaded",
            ],
            # Ownership/preparation signals ONLY. Generic nouns like "case",
            # "court", "charges", "fir", "evidence" were removed because they
            # also appear in purely informational questions about public cases
            # (e.g. "tell me about the baba ram rahim case"), which were being
            # misrouted to the upload-required case-preparation agent.
            UserIntent.CASE_PREPARATION: [
                "prepare",
                "litigation",
                "strategy",
                "my case",
                "my bail",
                "my defense",
                "my defence",
                "my matter",
                "my client",
                "prepare my",
                "build my case",
                "represent me",
            ],
            UserIntent.PLEADING_DRAFT: [
                "draft",
                "write",
                "petition",
                "memo",
                "letter",
                "cease",
                "application",
                "affidavit",
            ],
            # Document-action signals ONLY. Bare "fir"/"judgment"/"chargesheet"/
            # "read" were removed — they appear in informational queries ("tell
            # me about the X judgment") and falsely triggered the upload prompt.
            # Prefer phrases that imply an attached/local file — bare "summary of"
            # alone would steal research queries like "summary of the Sanjay Dutt case".
            # File+summarize is also handled by the has_file early path in classify().
            UserIntent.DOC_PARSING: [
                "parse",
                "extract",
                "analyze document",
                "analyse document",
                "summarize document",
                "summarise document",
                "summarize this",
                "summarise this",
                "summarize the",
                "summarise the",
                "summary of this",
                "summary of the pdf",
                "summary of the document",
                "summary of the file",
                "summary of this pdf",
                "summary of this document",
                "summary of this file",
                "give me summary of this",
                "give me a summary of this",
                "this document",
                "this pdf",
                "the pdf",
                "this file",
                "the attached",
                "uploaded",
                "attachment",
            ],
            UserIntent.CONFLICT_CHECK: [
                "conflict",
                "conflict of interest",
                "represent",
                "both",
                "opposing",
                "parties",
            ],
        }

    def _keyword_match(
        self,
        query: str,
        *,
        ui_mode: str | None = None,
    ) -> IntentResult | None:
        """Fast keyword-based detection."""
        query_lower = query.lower()
        scores: dict[UserIntent, tuple[int, float]] = {}

        for intent, keywords in self.keywords.items():
            match_count = sum(1 for kw in keywords if kw in query_lower)
            if match_count > 0:
                scores[intent] = (match_count, match_count / len(keywords))

        if not scores:
            return None

        hinted_intent = _intent_from_ui_mode(ui_mode)

        def _sort_key(intent: UserIntent) -> tuple[int, int, int, float]:
            match_count, ratio = scores[intent]
            agent_priority = 0 if intent in _DIRECT_LLM_INTENTS else 1
            mode_hint = 1 if hinted_intent is not None and intent == hinted_intent else 0
            return (match_count, mode_hint, agent_priority, ratio)

        best_intent = max(scores, key=_sort_key)
        _, confidence = scores[best_intent]
        confidence = min(confidence, 0.99)

        agent_required = None
        if best_intent not in _DIRECT_LLM_INTENTS:
            agent_required = best_intent

        return IntentResult(
            primary_intent=best_intent,
            secondary_intents=[],
            confidence=confidence,
            reasoning=f"Keyword match: {confidence:.0%}",
            requires_upload=best_intent in _UPLOAD_INTENTS,
            requires_web_retrieval=best_intent in _WEB_RETRIEVAL_INTENTS,
            agent_required=agent_required,
        )

    async def _llm_classify(
        self,
        query: str,
        tenant_context: dict[str, Any] | None = None,
        conversation_history: list[dict[str, str]] | None = None,
    ) -> IntentResult:
        """Use LLM to classify ambiguous queries, optionally with conversation history."""
        ctx = tenant_context or {}
        ui_mode = ctx.get("ui_mode")
        ui_mode_line = ""
        if ui_mode:
            ui_mode_line = (
                f'\nUser selected UI mode: "{ui_mode}". '
                "Treat as a soft hint only; classify from query content.\n"
            )

        intent_options = [
            "GENERAL_LEGAL_INFO",
            "DEFINITION_LOOKUP",
            "LEGAL_RESEARCH",
            "CONTRACT_REVIEW",
            "CASE_PREPARATION",
            "PLEADING_DRAFT",
            "DOC_PARSING",
            "CONFLICT_CHECK",
            "UNCLEAR",
            "OUT_OF_SCOPE",
        ]

        history_block = ""
        if conversation_history:
            recent = conversation_history[-4:]  # last 2 turns (user+assistant)
            lines = []
            for msg in recent:
                role = msg.get("role", "unknown").capitalize()
                content = msg.get("content", "")[:200]
                lines.append(f"{role}: {content}")
            history_block = (
                "\nRecent conversation context (use this to understand the current query):\n"
                + "\n".join(lines)
                +                 "\n\nIMPORTANT: If the current query is a follow-up or references the above "
                "conversation, classify based on the COMBINED context, not the current query alone. "
                "Prefer a specific intent (usually LEGAL_RESEARCH for informational questions) over "
                "UNCLEAR when context clarifies the topic. Only choose CASE_PREPARATION / "
                "CONTRACT_REVIEW / DOC_PARSING when the user is clearly working on THEIR OWN matter "
                "or documents, never just because a case or document is mentioned.\n"
            )

        prompt = f"""You classify a user's message into ONE primary intent for an \
Indian legal assistant.

Available intents: {", ".join(intent_options)}

Intent definitions:
- GENERAL_LEGAL_INFO / DEFINITION_LOOKUP: general explanation or definition of a \
legal term or concept (e.g. "what is mens rea"). NEVER use these when the user asks \
for the EXACT/verbatim text of a section, a quote from a statute, a current \
rate/figure/notification, or anything that must be looked up — those are LEGAL_RESEARCH. \
Also use GENERAL_LEGAL_INFO when the user asks about the ASSISTANT ITSELF — its own \
routing/process/architecture/model, e.g. "what route do you take", "how do you decide \
which agent to use", "what model are you" — even if the message mentions "contract"/\
"policy"/"research"; these are meta-questions about the assistant, not legal questions.
- LEGAL_RESEARCH: ANY informational question about a law, statute, act, section, \
court case, judgment, legal proceeding, or public event with a legal angle. This \
includes "tell me about <X> case", "what is the <X> Act", "what happened in <X> \
attack/case", "quote section <N> exactly", "what is the current <rate/threshold>". \
This is the DEFAULT when the user wants an answer about the law or a case.
- CONTRACT_REVIEW: the user wants THEIR OWN contract/agreement reviewed or analysed.
- CASE_PREPARATION: the user is preparing THEIR OWN legal matter (their bail, their \
defense, their FIR/chargesheet) and wants help with strategy/arguments/documents. \
Do NOT use this just because the message contains the word "case" — asking ABOUT a \
public or famous case is LEGAL_RESEARCH.
- PLEADING_DRAFT: the user wants you to draft a document (petition, notice, letter, \
affidavit, memo).
- DOC_PARSING / DOC_SUMMARIZATION: the user wants you to read/parse/summarize a \
specific document they uploaded or attached (PDF, file, contract extract).
- CONFLICT_CHECK: conflict-of-interest check between named parties.
- OUT_OF_SCOPE: clearly not about law at all.
- UNCLEAR: only if you genuinely cannot tell what they want.

Examples — DOC_PARSING (summarize/read an attached or named file):
- "give me summary of this pdf" -> DOC_PARSING
- "summarize this document" -> DOC_PARSING
- "summarise the attached file" -> DOC_PARSING
- "what does this PDF say?" -> DOC_PARSING

Examples — LEGAL_RESEARCH (no document needed; research/advisory answer):
- "tell me about the Sanjay Dutt case" -> LEGAL_RESEARCH
- "i am asking about the Arms Act on actor Sanjay Dutt" -> LEGAL_RESEARCH
- "tell me about the 26/11 Taj hotel attack" -> LEGAL_RESEARCH
- "what is the punishment for theft under BNS 303" -> LEGAL_RESEARCH
- "what are our risks if we fired someone without a written warning?" -> LEGAL_RESEARCH
- "he's threatening to file a case — what are our options?" -> LEGAL_RESEARCH
- "what is the worst case scenario for us financially?" -> LEGAL_RESEARCH
- "i received a legal notice for copyright infringement, what should i do?" -> LEGAL_RESEARCH
- "we got a notice from the labour commissioner, what are our rights?" -> LEGAL_RESEARCH
- "is terminating an employee without notice legal in india?" -> LEGAL_RESEARCH
- "what are the legal consequences of not paying rent?" -> LEGAL_RESEARCH

Examples — CONTRACT_REVIEW (user wants THEIR OWN contract checked; often with upload):
- "review my vendor NDA" -> CONTRACT_REVIEW
- "review this contract" -> CONTRACT_REVIEW
- "check this contract against our policy" -> CONTRACT_REVIEW
- "Do a full compliance review of this entire contract against our knowledge base policies" -> CONTRACT_REVIEW
- "Flag red flags in this agreement vs our playbook" -> CONTRACT_REVIEW
Do NOT choose LEGAL_RESEARCH for those just because the query mentions \
"compliance", "knowledge base", or "policies" — that is still contract review.

Examples — CASE_PREPARATION (user needs to prepare THEIR OWN case documents):
- "help me prepare my bail application" -> CASE_PREPARATION
- "draft a legal notice for unpaid dues" -> PLEADING_DRAFT
- "analyze this FIR and tell me if the charges are correct" -> CASE_PREPARATION (has document)

Examples — GENERAL_LEGAL_INFO (meta-question about the assistant itself):
- "what route do you take for this, are you comparing this contract with policies from a knowledge base?" -> GENERAL_LEGAL_INFO
- "how do you decide which agent to use" -> GENERAL_LEGAL_INFO
- "what model are you built on" -> GENERAL_LEGAL_INFO
{ui_mode_line}{history_block}
Current query: "{query}"

Respond ONLY in JSON (no other text):
{{
    "primary_intent": "LEGAL_RESEARCH",
    "confidence": 0.85,
    "reasoning": "Brief reason in 1 sentence",
    "requires_upload": false,
    "requires_web_retrieval": true,
    "agent_required": "LEGAL_RESEARCH"
}}

Rules:
- confidence: 0.0 to 1.0
- agent_required: null if no agent needed, else intent name
- Prefer LEGAL_RESEARCH for any question asking about a law, a case, or a legal topic.
- Do NOT default to LEGAL_RESEARCH when the question is about the assistant's own \
process/routing/model rather than a law or case — that is GENERAL_LEGAL_INFO.
- CRITICAL: "What are our risks?", "What should I do?", "Is this legal?", \
"I received a legal notice", "He is threatening to sue" are ALL LEGAL_RESEARCH — \
the user wants advice, not to upload documents. requires_upload must be false.
- Only choose CASE_PREPARATION / CONTRACT_REVIEW / DOC_PARSING when the user is \
clearly asking you to READ or PREPARE a specific document they have.
- If an upload is present (or the query clearly refers to an attached contract) \
and the user asks to review/check/compliance-review it against policy/playbook/\
knowledge base, choose CONTRACT_REVIEW — never LEGAL_RESEARCH.
- If the user asks for a summary/summary of a PDF/file/document (especially with \
an upload), choose DOC_PARSING — do NOT choose LEGAL_RESEARCH.
- If genuinely not about law at all → OUT_OF_SCOPE
- Do NOT return UNCLEAR if the conversation history makes the intent clear
"""

        try:
            if self.llm is None:
                raise RuntimeError("LLM client not configured")

            response = await self.llm.call(prompt, model="summarizer")
            result_json = json.loads(_strip_json_fences(response))

            agent_raw = result_json.get("agent_required")
            agent_required = UserIntent[agent_raw] if agent_raw else None

            return IntentResult(
                primary_intent=UserIntent[result_json["primary_intent"]],
                secondary_intents=[],
                confidence=float(result_json["confidence"]),
                reasoning=str(result_json["reasoning"]),
                requires_upload=bool(result_json.get("requires_upload", False)),
                requires_web_retrieval=bool(result_json.get("requires_web_retrieval", False)),
                agent_required=agent_required,
            )
        except Exception:
            fallback = self._keyword_match(query, ui_mode=ui_mode)
            if fallback:
                return fallback

            return IntentResult(
                primary_intent=UserIntent.UNCLEAR,
                secondary_intents=[],
                confidence=0.0,
                reasoning="LLM classification failed",
                requires_upload=False,
                requires_web_retrieval=False,
                agent_required=None,
            )

    def _detect_reference_terms(self, query: str) -> bool:
        """Return True if the query contains terms that reference prior context."""
        query_lower = query.lower()
        for term in _REFERENCE_TERMS:
            pattern = r"(?<!\w)" + re.escape(term) + r"(?!\w)"
            if re.search(pattern, query_lower):
                return True
        return False

    def _intent_from_history(
        self, history: list[dict[str, str]]
    ) -> IntentResult | None:
        """Try to derive a plausible intent from the most recent user message in history."""
        for msg in reversed(history):
            if msg.get("role") == "user":
                content = msg.get("content", "")
                result = self._keyword_match(content)
                if result and result.primary_intent not in (
                    UserIntent.UNCLEAR,
                ):
                    return IntentResult(
                        primary_intent=result.primary_intent,
                        secondary_intents=[],
                        confidence=max(result.confidence, 0.60),
                        reasoning=f"Inferred from conversation history: {result.reasoning}",
                        requires_upload=result.requires_upload,
                        requires_web_retrieval=result.requires_web_retrieval,
                        agent_required=result.agent_required,
                    )
        return None

    def _merge_results(
        self,
        keyword_result: IntentResult | None,
        llm_result: IntentResult,
    ) -> IntentResult:
        """Merge keyword and LLM results, prefer higher confidence."""
        if not keyword_result:
            if llm_result.confidence < LLM_CONFIDENCE_THRESHOLD:
                return IntentResult(
                    primary_intent=UserIntent.UNCLEAR,
                    secondary_intents=[],
                    confidence=llm_result.confidence,
                    reasoning="LLM confidence below threshold",
                    requires_upload=False,
                    requires_web_retrieval=False,
                    agent_required=None,
                )
            return llm_result

        if llm_result.confidence < LLM_CONFIDENCE_THRESHOLD:
            return keyword_result

        if keyword_result.confidence >= llm_result.confidence:
            return keyword_result
        return llm_result


def _strip_json_fences(text: str) -> str:
    """Remove markdown code fences from LLM JSON output."""
    stripped = text.strip()
    if stripped.startswith("```"):
        stripped = re.sub(r"^```(?:json)?\s*", "", stripped)
        stripped = re.sub(r"\s*```$", "", stripped)
    return stripped.strip()


_CHAT_SUMMARY_RE = re.compile(
    r"\b("
    r"summarize\s+(our|this)\s+(chat|conversation|discussion)|"
    r"summarise\s+(our|this)\s+(chat|conversation|discussion)|"
    r"recap\s+(our|this)\s+(chat|conversation|discussion)|"
    r"what\s+did\s+we\s+discuss|"
    r"our\s+conversation|"
    r"this\s+chat|"
    r"summary\s+of\s+our\s+conversation"
    r")\b",
    re.IGNORECASE,
)

_DEICTIC_DOC_RE = re.compile(
    r"\b("
    r"this\s+(pdf|document|file|attachment|contract|agreement|nda|msa|sow|report)|"
    r"the\s+(pdf|document|file|attachment|contract|agreement|nda|msa|sow|report)|"
    r"under\s+this\s+(agreement|contract|nda)|"
    r"in\s+this\s+(agreement|contract|nda)|"
    r"attached|uploaded|\.pdf"
    r")\b",
    re.IGNORECASE,
)

_SUMMARIZATION_VERB_RE = re.compile(
    r"\b("
    r"summarize|summarise|summary|summerize|sumarize|summarie|"
    r"tl;?dr|tldr|"
    r"brief\s+me|"
    r"key\s+points|main\s+points|takeaways|"
    r"gist|recap|in\s+short|bottom\s+line|"
    r"parse|extract|"
    r"what\s+does\s+(this|it)\s+say|"
    r"read\s+(this|the)\s+(pdf|document|file)"
    r")\b",
    re.IGNORECASE,
)

_DOC_SUMMARY_RE = _SUMMARIZATION_VERB_RE

# Explicit review/compliance verbs that must win over a bare deictic file
# reference — "review this contract" is not a summarization request just
# because it mentions "this contract".
_REVIEW_INTENT_RE = re.compile(
    r"\b(review|redline|compliance|comply|clause|nda|msa|polic\w*)\b",
    re.IGNORECASE,
)

_CONTRACT_DOC_RE = re.compile(
    r"\b("
    r"contract|agreement|nda|msa|sow|"
    r"this\s+(pdf|document|file|attachment|contract|agreement)|"
    r"the\s+(pdf|document|file|attachment|contract|agreement)|"
    r"attached|uploaded"
    r")\b",
    re.IGNORECASE,
)

_POLICY_COMPARE_RE = re.compile(
    r"\b("
    r"polic\w*|playbook|knowledge\s*base|company\s+standard|"
    r"our\s+(rules|standards|playbook)"
    r")\b",
    re.IGNORECASE,
)

_REVIEW_ACTION_RE = re.compile(
    r"\b("
    r"review|redline|compliance|comply|deviat\w*|red\s*flags?|"
    r"check|compare|against"
    r")\b",
    re.IGNORECASE,
)


def _looks_like_contract_review_request(query: str) -> bool:
    """True when an attached-file query asks to review/check a contract (vs policies)."""
    if not (query or "").strip():
        return False
    has_action = bool(_REVIEW_ACTION_RE.search(query))
    has_contract = bool(_CONTRACT_DOC_RE.search(query))
    has_policy = bool(_POLICY_COMPARE_RE.search(query))
    # "review this contract" / "check the attached agreement"
    if has_action and has_contract:
        return True
    # "full compliance review … against our knowledge base policies" with upload
    # (contract noun may be implied by the attachment alone)
    if has_action and has_policy and _REVIEW_INTENT_RE.search(query):
        return True
    return False

# Short / deictic asks that mean "the attached file" when an upload is present.
_FILE_DEICTIC_RE = re.compile(
    r"^\s*("
    r"this|that|it|"
    r"(please\s+)?(do\s+)?(it|this|that)|"
    r"the\s+(file|pdf|document|attachment|report)(\s+uploaded)?"
    r"|"
    r"(about|regarding|re)\s+(the\s+)?(pdf|file|document|attachment|upload)\b.*"
    r"|"
    r"i\s+am\s+talking\s+about\s+(the\s+)?(pdf|file|document|attachment|upload)\b.*"
    r"|"
    r".*\b(pdf|file|document|attachment)\s+uploaded\b.*"
    r")\s*[.!]?\s*$",
    re.IGNORECASE,
)


def _looks_like_chat_summary(query: str) -> bool:
    """True when the user asks to summarize the conversation, not a topic."""
    if not query:
        return False
    return bool(_CHAT_SUMMARY_RE.search(query))


def _looks_like_topic_research_summary(query: str) -> bool:
    """Topic summary without doc/chat anchor → legal research, not SummaryAgent."""
    if not query:
        return False
    if _DEICTIC_DOC_RE.search(query) or _looks_like_chat_summary(query):
        return False
    normalized = query.lower()
    if not re.search(r"\b(summary|summarize|summarise)\b", normalized):
        return False
    if re.search(
        r"\b(summary|summarize|summarise)\s+of\s+"
        r"(?!this\b|the\s+(pdf|document|file)\b|our\b)",
        normalized,
    ):
        return True
    # e.g. "summarize the Sanjay Dutt case" — topic research, not chat/doc summary
    return bool(
        re.search(
            r"\b(summarize|summarise)\s+"
            r"(?!our\b|this\b)"
            r"(?!the\s+(pdf|document|file|attachment|contract|report)\b)",
            normalized,
        )
    )


def _looks_like_summarization_request(
    query: str,
    *,
    has_file: bool = False,
    has_history: bool = False,
    ui_mode: str | None = None,
) -> bool:
    """Broad detector for document or chat summarization requests."""
    if ui_mode and ui_mode.strip().lower() == "summary":
        return True
    if not query:
        # Bare upload with empty message still means "handle this file".
        return bool(has_file)
    if has_file and _FILE_DEICTIC_RE.search(query):
        return True
    if _looks_like_topic_research_summary(query) and not has_file:
        return False
    if _looks_like_chat_summary(query):
        return True
    if _SUMMARIZATION_VERB_RE.search(query):
        if has_file or _DEICTIC_DOC_RE.search(query):
            return True
        if has_history and re.search(
            r"\b(summarize|summarise|summerize|sumarize|summary|recap|brief|tl;?dr|tldr|gist|takeaways|key points)\b",
            query,
            re.IGNORECASE,
        ):
            return True
        return False
    # Attached file + "this pdf" / "the document" / "uploaded" without a verb —
    # but an explicit review/compliance verb takes precedence over a bare
    # deictic file reference (e.g. "review this contract" must not collapse
    # into a plain document summary).
    if has_file and _DEICTIC_DOC_RE.search(query) and _REVIEW_INTENT_RE.search(query):
        return False
    return bool(has_file and _DEICTIC_DOC_RE.search(query))


def _looks_like_document_summary(query: str) -> bool:
    """True when the user asks to summarize/parse an attached document/PDF."""
    return _looks_like_summarization_request(query, has_file=True)


def _looks_informational(query: str) -> bool:
    """True when the query opens like a request for information about a topic."""
    if not query:
        return False
    normalized = re.sub(r"[^\w\s]", " ", query.lower())
    normalized = re.sub(r"\s+", " ", normalized).strip()
    return any(normalized.startswith(opener) for opener in _INFORMATIONAL_OPENERS)


def _research_intent_result(reasoning: str) -> IntentResult:
    """Build a LEGAL_RESEARCH result used as the safe default for info queries."""
    return IntentResult(
        primary_intent=UserIntent.LEGAL_RESEARCH,
        secondary_intents=[],
        confidence=0.70,
        reasoning=reasoning,
        requires_upload=False,
        requires_web_retrieval=True,
        agent_required=UserIntent.LEGAL_RESEARCH,
    )


def _intent_from_ui_mode(ui_mode: str | None) -> UserIntent | None:
    """Map frontend mode label to a preferred intent for tie-breaking."""
    if not ui_mode:
        return None
    return _UI_MODE_HINT_INTENTS.get(ui_mode.strip().lower())


def _prior_history_is_advisory(history: list[dict[str, str]]) -> bool:
    """Return True when the most recent assistant turn looks like a research/advisory
    answer (not an upload request), meaning the current follow-up should also be
    research, not gated behind document upload.
    """
    for msg in reversed(history):
        if msg.get("role") == "assistant":
            content = msg.get("content", "").lower()
            # An upload-prompt response is short and contains these phrases
            upload_phrases = ("please upload", "upload your", "attach your", "upload the")
            if any(p in content for p in upload_phrases):
                return False
            # A research/advisory response is typically longer and mentions law
            if len(content) > 200:
                return True
            return False
    return False


