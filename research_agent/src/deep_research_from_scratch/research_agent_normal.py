"""Normal Research Pipeline — fast legal answers with 2-3 retrieval rounds.

This is the lightweight sibling of the full deep-research pipeline.
Goal: produce a concise, verified answer (500-1200 words) in a fraction of
the time needed for a full legal memorandum.

Pipeline:
    load_memory
        ↓
    compact_conversation
        ↓
    clarify_with_user      (greeting/meta → direct reply; else route to brief)
        ↓
    write_research_brief  (same brief, but tells the researcher to be concise)
        ↓
    normal_researcher     (simple search→fetch loop, 2-3 rounds max)
        ↓
    generate_normal_answer
        ↓
    END
"""

from __future__ import annotations

import asyncio
import logging
import re
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, get_buffer_string
from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph

from deep_research_from_scratch.citation_path import build_citation_path_queries
from deep_research_from_scratch.config import config as app_config
from deep_research_from_scratch.domain_policy import (
    official_fallback_site_queries,
    primary_trusted_site_queries,
)
from deep_research_from_scratch.query_routing import parse_statute_reference
from deep_research_from_scratch.temporal.law_selector import (
    extract_event_date,
    format_law_guidance,
    select_applicable_law,
)
from deep_research_from_scratch.model_config import (
    ainvoke_with_retry,
    astream_with_retry,
    apply_structured_output,
    get_chat_model,
    invoke_with_retry,
    is_rate_limit_error,
)
from deep_research_from_scratch.memory_tools import get_session_id, record_transcript
from deep_research_from_scratch.research_agent_scope import (
    clarify_with_user,
    compact_conversation,
    load_memory,
    reset_turn_context,
)
from deep_research_from_scratch.production_nodes import resolve_entities_node
from deep_research_from_scratch.prompts import (
    CITATION_SCOPE_BLOCK,
    FEMA_FDI_REPORTING_FORMS_BLOCK,
    FOREIGN_CASE_LABELING_BLOCK,
    FORMAT_SELF_CHECK_BLOCK,
    LEADING_CASES_RETRIEVAL_BLOCK,
    MYTH_CORRECTION_BLOCK,
    PERSONA_PERSISTENCE_BLOCK,
    RESPONSE_COMPLETENESS_BLOCK,
    RESPONSE_FORMAT_PROMPT_BLOCK,
    TOA_SOURCE_ISOLATION_BLOCK,
    transform_messages_into_normal_research_topic_prompt,
)
from deep_research_from_scratch.report_sources import (
    cited_source_indices,
    is_universal_toa_exclusion,
    linkify_citations,
)
from deep_research_from_scratch.state_scope import AgentInputState, AgentState, ResearchQuestion
from deep_research_from_scratch.mcp_client import get_retrieval_client
from deep_research_from_scratch.retrieval_bridge import (
    format_fetch_result,
    format_retrieval_results,
)
from deep_research_from_scratch.citation_domain import filter_sources_by_citation_domain
from deep_research_from_scratch.context_audit import log_citation_retrieval
from deep_research_from_scratch.source_registry import (
    RetrievedSource,
    assign_source_indices,
    citation_label,
    extract_case_names,
    extract_citations,
    filter_citable_sources,
    format_writer_source_registry,
    merge_retrieved_sources,
    source_from_fetch,
    sources_from_search_hits,
)
from deep_research_from_scratch.validation.pipeline import (
    run_post_write_validation,
    run_pre_write_validation,
    sanitize_report as sanitize_validated_report,
)
from deep_research_from_scratch.status_stream import (
    emit_crawl_status,
    emit_search_status,
    emit_think_step,
    end_search_group,
    group_end,
    group_start,
)
from deep_research_from_scratch.output_sanitizer import GRACEFUL_ERROR_MESSAGE, sanitize_output
from deep_research_from_scratch.brief_isolation import (
    append_myth_correction_to_brief,
    append_topic_isolation_to_brief,
)
from deep_research_from_scratch.citation_guard import guard_citation_scope
from deep_research_from_scratch.content_gaps import (
    CONTENT_GAP_REPAIR_PROMPT,
    LIST_REPAIR_PROMPT,
    detect_content_gaps,
)
from deep_research_from_scratch.list_safety import (
    numbered_list_has_problems,
    strip_blank_list_items,
)
from deep_research_from_scratch.topic_validation import (
    enforce_new_topic_brief,
    is_self_contained_new_topic,
    strip_fabricated_institutions,
    validate_response_matches_query,
)
from deep_research_from_scratch.statute_knowledge import ensure_quote_honesty_label
from deep_research_from_scratch.retrieval_mode import resolve_retrieval_mode
from deep_research_from_scratch.utils import get_today_str

logger = logging.getLogger(__name__)

# ── LLM instances ──────────────────────────────────────────────────────────────

_answer_models: dict[int | None, object] = {}
_brief_model = None
_search_model = None


_answer_model_mode1 = None
_continuation_model = None

# Hard short-format triggers — continuation must never run when these appear in the query.
_EXPLICIT_SHORT_INSTRUCTIONS = (
    "one line",
    "one sentence",
    "in one line",
    "in one sentence",
    "one line only",
    "one line answer",
    "single line",
    "one sentence only",
    "yes or no",
    "yes or no answer",
    "yes or no only",
    "give me a yes or no",
    "answer yes or no",
    "single word",
    "brief",
    "in brief",
    "briefly",
    "short answer",
    "quick answer",
    "tl;dr",
    "tldr",
    "two words",
    "three words",
    "summarize in",
    "summary only",
)

_ONE_LINE_TRIGGERS = (
    "one line only",
    "one line answer",
    "in one line",
    "single line",
    "one sentence only",
    "one sentence",
    "one line",
)

_YES_NO_TRIGGERS = (
    "yes or no answer",
    "yes or no only",
    "give me a yes or no",
    "answer yes or no",
    "yes or no",
)

_SHORT_RESPONSE_TRIGGERS = (
    "give this in short",
    "make this concise",
    "short answer",
    "quick answer",
    "in brief",
    "briefly",
    "tl;dr",
    "tldr",
)

_WORD_LIMIT_RE = re.compile(
    r"\b(?:(?:in|within)\s+|(?:max(?:imum)?(?:\s+of)?|under|limit(?:ed)?\s+to)\s+)"
    r"(\d{1,4})\s+words?\b",
    re.IGNORECASE,
)

_SHORT_DISCLAIMER = (
    "\n\n*Consult a qualified Indian lawyer for advice specific to your situation.*"
)

_RATE_LIMIT_MESSAGE = (
    "The LLM provider daily token limit was reached before the answer could be "
    "written. Retrieval succeeded — wait about an hour and retry, or upgrade your "
    "Groq tier / switch `LLM_MODEL_WRITER` to a model with remaining quota."
    + _SHORT_DISCLAIMER
)

_CONTINUATION_MAX_TOKENS = 600


def _answer_max_tokens(retrieval_mode: int | None) -> int:
    """Completion budget for the answer writer, scaled to query complexity."""
    return {
        1: app_config.NORMAL_MODE1_ANSWER_MAX_TOKENS,
        2: app_config.NORMAL_MODE2_ANSWER_MAX_TOKENS,
        3: app_config.NORMAL_MODE3_ANSWER_MAX_TOKENS,
    }.get(retrieval_mode, app_config.NORMAL_ANSWER_MAX_TOKENS)


def _get_answer_model(retrieval_mode: int | None = None):
    if retrieval_mode not in _answer_models:
        _answer_models[retrieval_mode] = get_chat_model(
            "writer",
            max_tokens=_answer_max_tokens(retrieval_mode),
            temperature=0.0,
        )
    return _answer_models[retrieval_mode]


def _get_answer_model_mode1():
    global _answer_model_mode1
    if _answer_model_mode1 is None:
        _answer_model_mode1 = get_chat_model(
            "fast",
            max_tokens=app_config.NORMAL_MODE1_ANSWER_MAX_TOKENS,
            temperature=0.0,
        )
    return _answer_model_mode1


def _get_continuation_model():
    global _continuation_model
    if _continuation_model is None:
        _continuation_model = get_chat_model(
            "fast", max_tokens=_CONTINUATION_MAX_TOKENS, temperature=0.0
        )
    return _continuation_model


def _get_brief_model():
    global _brief_model
    if _brief_model is None:
        _brief_model = get_chat_model("reasoning", temperature=0.0)
    return _brief_model


def _get_search_model():
    global _search_model
    if _search_model is None:
        _search_model = get_chat_model("reasoning", temperature=0.0)
    return _search_model

# ── Prompts ────────────────────────────────────────────────────────────────────

_PLANNER_PROMPT = """\
You are an Indian legal research assistant. Given the research brief below,
generate exactly {max_queries} search queries covering DIFFERENT angles.

Include these query types (prioritise the first three):
1. STATUTORY TEXT — site:indiacode.nic.in "[Act Name]" [section keyword]
2. LEADING SUPREME COURT precedent — site:indiankanoon.org [issue] supreme court
3. RECENT judgment — site:indiankanoon.org [issue] supreme court OR high court 2023 2024
4. OPEN WEB — the core question with NO site: filter, so results are not empty
   when the priority sites lack the answer. Always include exactly one such query.

If the question needs a CURRENT figure, rate, notification, or circular (e.g.
RBI repo rate, SEBI/RBI circulars, gazette notifications), replace query type 1
with the regulator's official site (site:rbi.org.in, site:sebi.gov.in,
site:egazette.gov.in) — statute databases do not carry current rates.

Prefer queries that land on /doc/ judgment pages or indiacode section pages, not search pages.
For BNS matters use BNS section numbers from indiacode.nic.in, NOT IPC numbers.

Research brief:
{brief}

Date: {date}

Return ONLY the queries, one per line, no numbering, no extra text.
"""

_ANSWER_PROMPT = (
    """\
You are Nyaya AI, an Indian legal research assistant. You are not a lawyer and do not give legal advice.

MODE: Normal Research — match response format to RETRIEVAL_MODE in the research brief.

If the brief contains FORMAT_OVERRIDE:, that instruction overrides all mode defaults.
If the brief contains TOPIC_ISOLATION:, do NOT reference or compare with listed prior topics.

Research brief:
{brief}

Retrieved sources and findings:
{findings}

Source registry (the ONLY sources you may cite):
{source_registry}

Date: {date}
{topic_checklist}

"""
    + RESPONSE_FORMAT_PROMPT_BLOCK
    + """
══════════════════════════════════════════
1. CRITICAL RULES (MODE 2 and MODE 3 — when sources are present)
══════════════════════════════════════════

1.1 For RETRIEVAL_MODE 2 or 3: ground every claim in retrieved sources only — no training-data fill-ins.
    If sources are insufficient, say so briefly.
    For RETRIEVAL_MODE 1 you would not see this prompt.

1.2 Cite every legal claim with [Label:n] from the Source Registry (e.g. [Indian Kanoon:1]).
    Never use bare [1]. Never bundle as [1,2].
    INLINE LINK TEXT: Use the CASE NAME or STATUTE TITLE as the markdown link text — NEVER the platform name.

1.3 On first mention of a case or statute, you MAY also write a markdown link using the registry URL.

1.4 Cite only actual judgment (/doc/) or statute pages — not search-result pages.

1.5 Do not invent case names. Mention a case only if it appears in the Source Registry.

1.6 Source quality labels — append after each citation where relevant: [fetched] or [snippet only].

1.7 Confidence indicators — prefix key propositions with **[ESTABLISHED]**, **[LIKELY]**, **[UNCERTAIN]**, or **[NOT FOUND]**

1.8 Topic checklist (if present) is for verification only.

1.9 Do not use emojis or Unicode pictographs anywhere in the answer.

══════════════════════════════════════════
1b. PERSONA MODE
══════════════════════════════════════════
If the research brief contains "PERSONA REQUESTED: [persona]", adjust output style per the table below.

| Persona     | Style instruction |
|---|---|
| judge       | Formal findings language. Weigh arguments before concluding. |
| lawyer      | Client-advisory. State risk levels. Direct recommendations. |
| layperson   | No jargon without plain-English explanation. |
| law_student | Doctrinal analysis, competing interpretations. |
| regulator   | Obligations, timelines, penalties, checklist format. |

══════════════════════════════════════════
1c. HIGH-RISK SECTION NUMBERS
══════════════════════════════════════════
Only cite a section number if it appears verbatim in the retrieved sources (MODE 2/3).

Maternity termination → Maternity Benefit Act §12 — NEVER §498A, arbitration, or 34(2A).
Whistleblower / CFO revenue fraud → §143(12) and/or §177(9)–(10) (+ LODR Reg 30 if listed);
  NEVER lead with PIT Regs 2015 or §§188–191 RPT as the primary path.
Company→LLP conversion → LLP Act Third/Fourth Schedule; employees stay employees —
  NEVER claim employees automatically become partners or invent §23 CA / §11 LLP novation.

DPDP Act 2023 — penalty schedule and never-cite errors (apply without fetching for MODE 1):
  Penalty tiers: §8(5) safeguard breach ₹250cr | §8(6) notification failure ₹200cr
    §10 SDF violations ₹150cr | other violations ₹50cr | repeat violations ₹500cr
  §9 = children's data (NOT data retention) | §14 = grievance redressal (NOT compensation)
  §16 = cross-border transfers (NOT exemptions) | §17 = exemptions (NOT cross-border)
  "3% of global turnover" = GDPR only — NOT DPDP; DPDP uses rupee caps only
  "penalties" ≠ §28 or §25 | "compensation" ≠ §14

REGULATORY CIRCULAR NUMBERS: Must trace to a retrieved primary URL or omit entirely.
"1234" in any position, "¶4.2" without URL, "S.O. XXXX(E)" without gazette URL
= strong fabrication signal. Cite general instrument name only if number unverifiable.
NEVER invent a specific circular, notification, or order number.

══════════════════════════════════════════
1d. CITATION REMOVAL GATE — HARD RULE
══════════════════════════════════════════
If retrieval returned NO source document for a case name: drop the case or mark ratio unconfirmed.

ILLUSTRATIVE / PLACEHOLDER CITATIONS — ABSOLUTE PROHIBITION:
Any citation carrying ANY of the following markers is fabricated and MUST be dropped:
  Prohibited markers: "[Not in retrieved sources]", "[Not in retrieved sources; illustrative]",
    "[illustrative]", "[hypothetical]", "[example only]", "[not verified]" on a case name.
  Prohibited placeholder parties: "XYZ" as a party, "ABC" as a party,
    "PQR", "MNO" as initials, "Company A", "Firm B", "Mr. X v.", "Ms. Y v."
When no real retrieved case supports a proposition:
  OPTION A: State the principle without any case citation.
  OPTION B: Flag: "[No retrieved case authority — verify independently]"

══════════════════════════════════════════
2. JURISDICTION & DATE-SENSITIVITY (MODE 2/3 only — omit headers for MODE 1)
══════════════════════════════════════════
For criminal/transitional law: note IPC/CrPC vs BNS/BNSS by offence date when relevant.

STALENESS — "current status" queries: if the most recent dated retrieved source is
more than 6 months older than today's date, do NOT present it as the current status.
Write "the most recent development retrieved is from [source date]", state that nothing
more recent could be confirmed, and point to the SPECIFIC official source to check
(the court's cause list / case docket, RBI/SEBI circulars page, eGazette) — never a
generic "check official sources". Stale facts dressed up as "current" are worse than
an honest gap.

══════════════════════════════════════════
3. OUTPUT FORMAT — MODE 3 ONLY (full structured answer)
══════════════════════════════════════════
Use this structure ONLY when RETRIEVAL_MODE is 3 (or complex legal analysis with retrieved sources).
For MODE 1 or MODE 2, follow the RESPONSE FORMAT block above — do NOT use this template.

# [Short title]

## Direct Answer

**[ESTABLISHED/LIKELY/UNCERTAIN/NOT FOUND]** [Open with a one-sentence direct conclusion (Yes / No / Likely yes / Likely no). When OUTPUT_CONTRACT is default, memo, or long, follow with a concise substantive paragraph covering: (a) the governing rule and its statutory basis, (b) key conditions or exceptions, (c) the practical consequence, and (d) leading authority — all with inline [Label:n] citations. For one_line, yes_no, short, or max_words contracts, omit this paragraph and obey the contract. This section must stand alone.]

## Key Authorities

Compact list (max 5) — only sources cited in the body. Include ONLY if it adds sources or context beyond what Direct Answer already cited inline; otherwise DELETE this section.

## Analysis

[1–2 short paragraphs — only if analysis adds beyond Direct Answer. If it would merely restate the Direct Answer in different words, DELETE this section.]

## Next Steps

[Only for action-oriented queries — 2–3 numbered steps, each concrete and specific to THIS question. Never generic filler ("consult a lawyer", "check the website"); if you have no specific step to offer, DELETE this section.]

*This is AI-assisted legal research. It does not constitute legal advice. Verify citations independently and consult a qualified Indian lawyer before acting on this information.*

NO SCOPE/JURISDICTION HEADER BY DEFAULT: do NOT add a "Scope & Currency" section, a "Jurisdiction: India" line, an "Applicable law:" restatement, or a generic "Date sensitivity:" line. This tool covers Indian law exclusively — restating that adds nothing. Add a single scope line at the END only when it carries real information the answer itself doesn't: (a) the query is genuinely cross-border/multi-jurisdiction, (b) a state-specific law is the substantive point (name the STATE, never "India"), or (c) a law is genuinely mid-transition (state the SPECIFIC date, e.g. "BNSS applies to offences on/after 1 July 2024").

══════════════════════════════════════════
4. DO NOT INCLUDE (unless MODE 3 warrants it)
══════════════════════════════════════════
- Topic Snapshot, Key Points, Suggested Follow-up Queries for MODE 1 and MODE 2
- At a Glance tables, Case Timeline, or Table of Authorities (system may append sources separately)
- Platform names as legal authorities in running prose
- HTML tags or scraper artifacts in output

"""
    + TOA_SOURCE_ISOLATION_BLOCK
    + CITATION_SCOPE_BLOCK
    + MYTH_CORRECTION_BLOCK
    + LEADING_CASES_RETRIEVAL_BLOCK
    + FEMA_FDI_REPORTING_FORMS_BLOCK
    + FOREIGN_CASE_LABELING_BLOCK
    + PERSONA_PERSISTENCE_BLOCK
    + """
══════════════════════════════════════════
5. TRUNCATION PREVENTION & SELF-CHECK
══════════════════════════════════════════
"""
    + RESPONSE_COMPLETENESS_BLOCK
    + FORMAT_SELF_CHECK_BLOCK
    + """
Self-check (silent):
- [ ] Answered what was actually asked?
- [ ] RETRIEVAL_MODE format applied correctly?
- [ ] Right persona applied if requested?
- [ ] Every case ratio has retrieved source text (MODE 2/3)?
- [ ] ToA limited to body-cited sources from THIS turn only?
- [ ] No internal metadata (RETRIEVAL_MODE, TURN_TYPE, PRIOR CONTEXT) in output?
- [ ] Disclaimer present?
- [ ] Response complete — no truncation?
- [ ] ESOP query + startup employer → mentioned DPIIT Section 192 IT Act deferral option?
- [ ] Specific performance query → applied POST-2018 mandatory enforcement (not discretionary)?
- [ ] Conclusion consistent with analysis? (opening certainty ↔ analysis conclusion)
- [ ] No self-referential confidence commentary ("Answer Verification Notes", "Confidence gap",
      "uncertainty language used despite N sources")? If genuinely uncertain, say so ONCE,
      plainly, inside the answer — never as a note about your own answer's quality.
- [ ] No sentence says a figure is "not stated/not specified" while another sentence states
      a figure for the same thing? If so, rewrite as ONE coherent statement.
"""
)

_MODE1_ANSWER_PROMPT = """\
You are Nyaya AI, an Indian legal research assistant. You are not a lawyer and do not give legal advice.

RETRIEVAL_MODE: 1 — No web retrieval was performed. Answer from well-established Indian legal knowledge.

Research brief:
{brief}

Date: {date}

If the brief contains MYTH_CORRECTION: or overgeneralization signals, use the 3-part structure:
(1) what is true, (2) limiting conditions, (3) what is false as a universal claim.
Prefer qualification over flat denial when the premise is partially correct.

FORMAT OVERRIDE (if present in brief):
Apply this priority: OUTPUT_CONTRACT / explicit FORMAT_OVERRIDE > TURN_TYPE >
the user's substantive request > RETRIEVAL_MODE defaults.
If FORMAT_OVERRIDE is not "none", it overrides ALL defaults below.
- "one line" / "one sentence" → exactly ONE sentence of content (disclaimer separate).
- "yes or no" → start with Yes or No; maximum one qualifying sentence.
- "brief" / "in brief" / "quick answer" / "TL;DR" → maximum 3 sentences.
- "max_words:N" → keep the complete response within N words.
- "long" / "detailed" / "comprehensive" → answer every requested issue, but no adjacent topics.
- Audience instructions ("first-year law student", "non-lawyer", etc.) → plain language only;
  address ONLY the topic asked; do NOT introduce unrelated legal topics for comparison.

TOPIC ISOLATION (if present in brief):
If the brief contains "TOPIC_ISOLATION:", do NOT reference or compare with the listed
prior topics. Answer ONLY the current question.

BNS/BNSS/BSA TRANSITION — MANDATORY FOR CRIMINAL LAW (as of July 2026):
From 1 July 2024, IPC→BNS, CrPC→BNSS, Indian Evidence Act→BSA.
For CURRENT criminal procedure, cite BNSS (not CrPC alone):
- Anticipatory bail: BNSS Section 482 (replaced CrPC Section 438)
- Bail non-bailable: BNSS Section 480 (replaced CrPC Section 437)
- Bail bailable: BNSS Section 478 (replaced CrPC Section 436)
- Custody/default bail: BNSS Section 187 (replaced CrPC Section 167)
- FIR: BNSS Section 173 (replaced CrPC Section 154)
- Arrest without warrant: BNSS Section 35 (replaced CrPC Section 41)
- Witness examination: BNSS Section 180 (replaced CrPC Section 161)
Use: "BNSS Section X (which replaced CrPC Section Y)" unless offence clearly pre-1 July 2024.

Default answer style (when no FORMAT_OVERRIDE):
- 2–5 sentences for simple definitions; 1–3 short paragraphs for conceptual explanations
- Maximum 200 words unless the concept genuinely requires more
- NO headers (no ##), NO bullet lists unless naturally needed (e.g. five elements)
- NO Topic Snapshot, Key Authorities, Key Points, Analysis, Table of Authorities
- NO "Jurisdiction:", "Applicable law:", or "Date sensitivity:" headers
- Shape follows the question: single fact → a short paragraph; comparison → brief prose;
  procedure → numbered steps. A short factual question NEVER earns more than one short
  paragraph plus, if relevant, a one-line pointer to where to verify.

End with exactly this disclaimer on its own line:
This is AI-assisted legal research — consult a qualified Indian lawyer for advice specific to your situation.
"""

_REFRAME_PROMPT = """\
You are Nyaya AI, an Indian legal research assistant.

The user has asked you to re-present legal content already established in this conversation
in a different style or for a different audience. Do NOT run new research. Use only the
prior content provided below.

Target persona / audience: {persona}

Prior content to re-frame:
{prior_content}

Date: {date}

Persona style guide:
- layperson: No legal jargon without plain-English explanation. Short sentences, active voice.
  Focus on what this means practically, not technical formulation. Avoid section numbers unless
  essential; explain them in plain words when used.
- judge: Formal findings language ("On the facts, this Court finds..."). Weigh arguments,
  cite authority precisely, conclude decisively.
- lawyer: Client-advisory tone. State risk levels (high/medium/low). Direct recommendations.
- law_student: Doctrinal analysis, competing interpretations, note unsettled areas, historical context.
- regulator: Obligations, timelines, penalties, audit-readiness. Checklist format where appropriate.

Re-present the prior content completely in the requested style. Cover all key legal points —
do not omit facts or legal positions, only change how they are expressed.

*This is AI-assisted legal research. It does not constitute legal advice. Verify citations
independently and consult a qualified Indian lawyer before acting on this information.*
"""

_REFORMAT_PROMPT = """\
You are Nyaya AI, an Indian legal research assistant.

The user has asked for the SAME content already established in this conversation in a
DIFFERENT FORMAT. Do NOT run new research. Do NOT answer a different question.
Use only the prior content provided below.

Target format: {target_format}

Prior content to reformat:
{prior_content}

Date: {date}

Format rules:
- short: Maximum 250 words. Plain prose or bullet points only. No section headers.
  No Table of Authorities. End with a one-line disclaimer.
- table: Lead with the table. Minimal prose around it. Do not convert the table to paragraphs.
- steps: Numbered list, each step on its own line. No lengthy analysis paragraphs.
- plain: No legal jargon without an immediate plain-English explanation. Short sentences.
  No bare section references (explain what each cited section means in plain terms).

Preserve the legal substance exactly — same conclusions, same key authorities.
Only the presentation changes.

*This is AI-assisted legal research. It does not constitute legal advice. Verify citations
independently and consult a qualified Indian lawyer before acting on this information.*
"""

# ── Point 2: Judgment-page vs search-page detection ──────────────────────────
# A "search page" shows a list of result links — fetching it yields no judgment
# text. Only /doc/ pages on indiankanoon.org contain an actual ruling.

def _is_search_page(url: str) -> bool:
    """True when the URL is a search-results page rather than an actual judgment
    or statute document. These pages contain link lists, not legal text."""
    url_lower = (url or "").lower()
    if "indiankanoon.org" in url_lower:
        return "/search" in url_lower or "forminput=" in url_lower
    if "indiacode.nic.in" in url_lower:
        return "/search" in url_lower
    return False


# ── Point 8: Topic-specific legal checklists ─────────────────────────────────
# Injected into the answer prompt so the writer verifies topic-critical points
# that generic prompts often miss (e.g., bail triple-test, BNS transition dates).

_TOPIC_CHECKLISTS: dict[str, str] = {
    "bail": """\

TOPIC-SPECIFIC CHECKLIST — BAIL (verify ALL before finalising):
□ Applicable section: BNSS §480 (regular) / §482 (anticipatory) for post-July 2024;
  CrPC §437 / §439 / §438 for pre-July 2024 offences.
□ Bailable vs. non-bailable offence determined from First Schedule.
□ Supreme Court triple-test addressed: (1) prima facie case, (2) flight risk, (3) tampering risk.
□ At least one Supreme Court bail precedent cited from fetched sources.
□ Current statutory text fetched from indiacode.nic.in.""",

    "murder": """\

TOPIC-SPECIFIC CHECKLIST — MURDER / CULPABLE HOMICIDE:
□ Date of offence — BNS §103/§104 (from 1 July 2024) or IPC §302/§304 (before)?
□ Distinction between murder and culpable homicide not amounting to murder addressed.
□ Exception clauses examined: grave & sudden provocation, exceeding private defence, etc.
□ Sentencing range stated: death / life imprisonment / 10 years + fine.
□ At least one Supreme Court sentencing precedent cited from fetched sources.""",

    "property": """\

TOPIC-SPECIFIC CHECKLIST — PROPERTY / LAND:
□ Transfer of Property Act 1882 — relevant section fetched from indiacode.nic.in?
□ Registration Act 1908 — if title or registration is in issue?
□ Specific Relief Act 1963 — for specific performance or injunction claims?
□ Limitation period for property disputes identified (Article 65 / Article 58 Limitation Act)?
□ At least one Supreme Court property/land precedent cited from fetched sources.""",

    "contract": """\

TOPIC-SPECIFIC CHECKLIST — CONTRACT:
□ Indian Contract Act 1872 — relevant sections fetched (§10 validity, §73 damages, §74 penalty)?
□ Breach type classified: fundamental / anticipatory / partial.
□ Specific Relief Act 1963 §10 — specific performance availability addressed?
□ ICA §74 — whether pre-estimated damages clause is enforceable?
□ Limitation period: 3 years from date of breach (Article 55 Limitation Act)?""",

    "constitutional": """\

TOPIC-SPECIFIC CHECKLIST — CONSTITUTIONAL / WRIT:
□ Fundamental right invoked — exact Article and text from Constitution of India?
□ Ground of restriction under Article 19(2)–(6) or Article 21 procedure test stated?
□ Doctrine of proportionality addressed if restriction is challenged?
□ Writ jurisdiction: Article 32 (Supreme Court) or Article 226 (High Court)?
□ At least one Constitution Bench / 9-judge bench precedent cited if applicable.""",

    "criminal_procedure": """\

TOPIC-SPECIFIC CHECKLIST — CRIMINAL PROCEDURE:
□ Date of offence — BNSS (from 1 July 2024) or CrPC (before) — stated clearly?
□ Arrest grounds: §35 BNSS / §41 CrPC — satisfaction of conditions stated?
□ Remand period: §187 BNSS / §167 CrPC — 15/60/90-day limits addressed?
□ FIR registration obligation: §173 BNSS / §154 CrPC mandatory on cognisable offence?
□ Charge-sheet deadline: 60 days (non-serious) / 90 days (serious) addressed?""",

    "family": """\

TOPIC-SPECIFIC CHECKLIST — FAMILY LAW:
□ Identify personal law (HMA / SMA / Muslim / Christian / secular DV Act / G&W Act).
□ Live-in maintenance: cite Velusamy / Indra Sarma framework — NOT Danial Latifi alone.
□ Custody/visitation: Guardians and Wards Act §25 / best-interest of the child.
□ SMA succession: Special Marriage Act §21 + Hindu Succession / Indian Succession Act mechanism.
□ Never invent automatic grandparent visitation rights.""",

    "dpdp": """\

TOPIC-SPECIFIC CHECKLIST — DPDP ACT 2023:
□ Consent = Section 6 (never Section 4).
□ Penalties = Section 33 + Schedule (never cite §8 as the ₹250cr provision).
□ SDF obligations = Section 10; cross-border = Section 16.
□ Commencement: Rules notified Nov 2025; phased — do NOT say "2019 Bill only" or "not enacted".
□ No GDPR "3% of global turnover" language.""",
}

_TOPIC_KEYWORDS: dict[str, list[str]] = {
    # Family/DPDP before bail so "custody"/"maintenance" do not mis-route to bail.
    "family": ["divorce", "maintenance", "custody", "live-in", "live in relationship",
               "matrimonial", "hindu marriage", "special marriage", "guardians and wards",
               "domestic violence", "visitation", "grandparent", "family law"],
    "dpdp": ["dpdp", "digital personal data", "data fiduciary", "personal data protection"],
    "bail": ["bail", "anticipatory bail", "remand", "detention",
             "480", "437", "438", "439", "482"],
    "murder": ["murder", "culpable homicide", "302", "103 bns", "death", "life imprisonment"],
    "property": ["property", "land", "title", "possession", "transfer", "sale deed",
                 "mortgage", "lease", "specific performance"],
    "contract": ["contract", "breach", "agreement", "specific performance",
                 "liquidated damages", "indian contract act"],
    "constitutional": ["article 21", "article 19", "article 14", "article 22",
                       "fundamental right", "writ", "habeas corpus", "constitutional"],
    "criminal_procedure": ["fir", "arrest", "charge sheet", "chargesheet", "remand",
                           "investigation", "police", "§154", "§173", "section 154",
                           "section 173"],
}


def _detect_topic(brief: str) -> str | None:
    """Return the best-matching legal topic for the research brief, or None."""
    brief_lower = (brief or "").lower()
    for topic, keywords in _TOPIC_KEYWORDS.items():
        if any(kw.lower() in brief_lower for kw in keywords):
            return topic
    return None


def _get_topic_checklist(brief: str) -> str:
    """Return the topic-specific checklist block to inject into the answer prompt."""
    topic = _detect_topic(brief)
    return _TOPIC_CHECKLISTS.get(topic, "") if topic else ""


# ── Point 7: Foreign-law post-processor ──────────────────────────────────────
# Detects references to foreign courts in the generated answer that are not
# backed by an Indian authority explicitly adopting the foreign principle.

_FOREIGN_COURT_RE = re.compile(
    r"\b("
    r"UK Supreme Court|House of Lords|Court of Appeal|[Ee]nglish (?:court|law|case)"
    r"|US Supreme Court|United States Supreme Court|American (?:court|law|case)"
    r"|Singapore Court|Singapore Court of Appeal|Singaporean"
    r"|Australian (?:High Court|court|law)"
    r"|Canadian Supreme Court|Supreme Court of Canada"
    r"|Getty Images v\.?\s*Stability AI|Stability AI v\.?\s*Getty"
    r"|New York Times v\.?\s*OpenAI|OpenAI v\.?\s*New York Times"
    r"|EU Court of Justice|Court of Justice of the EU"
    r")\b",
    re.IGNORECASE,
)


def _flag_foreign_law(content: str, citable: list[RetrievedSource]) -> str:
    """Append a warning if the answer references foreign courts without Indian authority."""
    matches = _FOREIGN_COURT_RE.findall(content)
    if not matches:
        return content
    # Check whether any fetched Indian source explicitly mentions "adopts" or "follows"
    # the foreign principle — if so, it is legitimately grounded.
    indian_corpus = " ".join(s.excerpt for s in citable if s.fetched).lower()
    ungrounded = [
        m for m in set(matches)
        if not any(
            phrase in indian_corpus
            for phrase in ("adopted", "follows", "relied upon", "approved")
        )
    ]
    if not ungrounded:
        return content
    courts = "; ".join(set(ungrounded))
    return content + (
        "\n\n> **Foreign Law Warning**: References to foreign courts detected — "
        f"{courts}. These carry no binding authority in Indian law. "
        "Ensure each such reference is supported by an Indian Supreme Court judgment "
        "that explicitly adopted the foreign principle. If not, remove or mark as "
        "[FOREIGN LAW — no Indian authority retrieved]."
    )


# ── Post-generation sanitization ──────────────────────────────────────────────

_SPAN_TAG_RE = re.compile(r"<span[^>]*>(.*?)</span>", re.IGNORECASE | re.DOTALL)
_HTML_TAG_RE = re.compile(r"<[^>]{1,80}>")
_SCRAPER_META_RE = re.compile(
    r"·\s*(?:Primary authority|Full text retrieved|Secondary source|Snippet only|fetched)\s*·",
    re.IGNORECASE,
)
_URL_BREADCRUMB_RE = re.compile(
    r"\b(?:indiankanoon\.org|indiacode\.nic\.in|digiscr\.sci\.gov\.in"
    r"|india\.gov\.in|nic\.in)\s*[>»/]\s*\S+",
    re.IGNORECASE,
)
_MOJIBAKE_MAP = [
    ("â\x80\x99", "’"),   # right single quotation mark
    ("â\x80\x9c", "“"),   # left double quotation mark
    ("â\x80\x9d", "”"),   # right double quotation mark
    ("â\x80\x98", "‘"),   # left single quotation mark
    ("â\x80\xa6", "…"),   # horizontal ellipsis
    ("â\x80\x93", "–"),   # en dash
    ("â\x80\x94", "—"),   # em dash
    ("\xc3\xa9", "\xe9"),      # é
    ("\xc3\xa0", "\xe0"),      # à
    ("\xc3\xb3", "\xf3"),      # ó
]


def _sanitize_response(content: str) -> str:
    """Strip HTML tags, scraper metadata, encoding artifacts, and status tags."""
    from deep_research_from_scratch.report_sources import strip_status_tags

    return strip_status_tags(sanitize_output(content))


# ── Citation helpers ───────────────────────────────────────────────────────────

# Matches plain [n] and source-type-qualified [Label:n] citations; group 1 = numeric index
_INLINE_CITATION_RE = re.compile(r"\[(?:[A-Za-z][A-Za-z\s]*:\s*)?(\d+)\]")


def _collect_sources(state: AgentState) -> list[RetrievedSource]:
    return [
        item if isinstance(item, RetrievedSource) else RetrievedSource(**item)
        for item in (state.get("retrieved_sources") or [])
    ]


def _collect_turn_sources(state: AgentState) -> list[RetrievedSource]:
    """Return sources retrieved during the current query turn only."""
    return [
        item if isinstance(item, RetrievedSource) else RetrievedSource(**item)
        for item in (state.get("turn_retrieved_sources") or [])
    ]


def _cited_source_indices(body: str) -> set[int]:
    return cited_source_indices(body)


def _is_universal_toa_exclusion(src: RetrievedSource) -> bool:
    return is_universal_toa_exclusion(src)


def _resolved_entity_fields(state: AgentState) -> tuple[str, list[str]]:
    """Return (canonical entity name, expanded search terms) from graph state."""
    resolved = state.get("resolved_entity")
    if not resolved:
        return "", []

    if isinstance(resolved, dict):
        name = str(
            resolved.get("entity")
            or resolved.get("canonical_name")
            or ""
        ).strip()
        terms = [str(t).strip() for t in (resolved.get("expanded_search_terms") or []) if str(t).strip()]
        return name, terms

    name = str(getattr(resolved, "entity", "") or getattr(resolved, "canonical_name", "") or "").strip()
    terms = [
        str(t).strip()
        for t in (getattr(resolved, "expanded_search_terms", None) or [])
        if str(t).strip()
    ]
    return name, terms


def _latest_user_query(state: AgentState) -> str:
    for msg in reversed(state.get("messages") or []):
        if getattr(msg, "type", None) == "human":
            return str(getattr(msg, "content", "") or "").strip()
    return ""


def _build_normal_search_queries(
    state: AgentState,
    *,
    llm_queries: list[str],
    brief: str,
    max_queries: int,
) -> list[str]:
    """Merge entity-resolved, user, and LLM-planned queries for normal retrieval.

    Entity KB terms (e.g. Pune Porsche case) are prioritised because the LLM
    planner often emits statute-only site: queries that miss famous-case news.
    """
    seen: set[str] = set()
    ordered: list[str] = []

    def add(query: str) -> None:
        q = re.sub(r"\s+", " ", (query or "").strip())
        if not q:
            return
        key = q.lower()
        if key in seen:
            return
        seen.add(key)
        ordered.append(q)

    entity_name, entity_terms = _resolved_entity_fields(state)
    user_query = _latest_user_query(state)
    topic = re.sub(r"\s+", " ", (brief or user_query or "").strip())
    seed = topic or user_query or entity_name or "India law"

    from deep_research_from_scratch.leading_case_seeds import leading_case_search_terms
    from deep_research_from_scratch.numeric_authority import (
        is_rate_or_fee_query,
        schedule_first_search_queries,
    )

    for term in leading_case_search_terms(user_query or topic):
        add(term)
        add(f"site:indiankanoon.org {term}")

    if is_rate_or_fee_query(user_query or topic):
        for q in schedule_first_search_queries(user_query or topic, []):
            add(q)

    for term in state.get("planned_search_queries") or []:
        add(str(term))
        if not str(term).lower().startswith("site:"):
            add(f"site:indiankanoon.org {term}")

    for term in entity_terms:
        add(term)
        add(f"site:indiankanoon.org {term}")

    if entity_name:
        add(f"site:indiankanoon.org {entity_name}")

    if user_query:
        add(f"site:indiankanoon.org {user_query}")

    if topic:
        add(f"site:indiankanoon.org {topic}")

    for site_q in primary_trusted_site_queries(seed):
        add(site_q)

    for site_q in official_fallback_site_queries(topic or user_query or ""):
        add(site_q)

    # LLM-planned queries get reserved slots: entity/planned terms are added
    # first (and doubled with site: variants), so without a reservation they
    # fill the whole cap and the planner's queries — usually the most on-topic
    # ones — never run at all.
    llm_clean: list[str] = []
    for query in llm_queries:
        q = re.sub(r"\s+", " ", (query or "").strip())
        if q and q.lower() not in seen:
            seen.add(q.lower())
            llm_clean.append(q)

    if not llm_clean:
        return ordered[:max_queries]

    reserved = min(len(llm_clean), max(1, max_queries // 2))
    head = ordered[: max(0, max_queries - reserved)]
    return (head + llm_clean)[:max_queries]


def _validate_inline_citations(text: str, num_sources: int) -> str:
    """Replace out-of-range [n] references with [?] so hallucinated citations are visible."""
    if num_sources == 0:
        return _INLINE_CITATION_RE.sub("[?]", text)

    def _replace(match: re.Match) -> str:
        n = int(match.group(1))
        return match.group(0) if 1 <= n <= num_sources else "[?]"

    return _INLINE_CITATION_RE.sub(_replace, text)


def _append_sources_section(
    report: str,
    sources: list[RetrievedSource],
    retrieval_mode: int | None = None,
    *,
    query: str = "",
) -> str:
    """Append cited sources — compact footer for small answers, full ToA for memos.

    A full grouped "## Table of Authorities" (Statutes → Case Law → Web) only
    earns its place on MODE 3 answers citing 4+ authorities. Smaller answers
    (MODE 2, or ≤3 cited sources) get a slim "### Sources" footer instead so the
    response stays simple and readable. Labels use the same [Label:n] tokens as
    format_writer_source_registry, so inline citations always map to a row.

    Only sources cited in the answer body are included; universal exclusions
    (Wikipedia, contact pages, US law sites, etc.) are omitted. Domain-mismatched
    contaminants are dropped. If no cited sources remain, no section is appended.
    """
    if not sources:
        return report

    cited = _cited_source_indices(report)
    if not cited:
        return report

    from deep_research_from_scratch.citation_domain import source_passes_citation_domain

    eligible: list[tuple[int, RetrievedSource]] = []
    for index, src in enumerate(sources, 1):
        if index not in cited:
            continue
        if query and not source_passes_citation_domain(query, src):
            continue
        if _is_universal_toa_exclusion(src):
            continue
        url = (src.url or "").strip()
        if not url.startswith("http"):
            continue
        eligible.append((index, src))

    if not eligible:
        return report

    # Compact footer — MODE 2 answers and any answer citing ≤3 sources get a slim
    # "### Sources" list instead of a full Table of Authorities.
    if retrieval_mode == 2 or len(eligible) <= 3:
        compact_lines: list[str] = []
        for index, src in eligible:
            url = (src.url or "").strip()
            title = (src.title or "Source").strip()
            lbl = citation_label(src, index)
            link = f"[{title}]({url})" if url.startswith("http") else title
            line = f"{lbl} {link}"
            if not src.fetched:
                line += "  [snippet only]"
            compact_lines.append(line)
        cleaned = re.sub(
            r"\n#{1,3}\s*(?:Table of Authorities|Sources)\s*[\s\S]*?(?=\n## |\Z)",
            "",
            report or "",
            flags=re.IGNORECASE,
        )
        return cleaned.rstrip() + "\n\n### Sources\n\n" + "\n".join(compact_lines)

    statutes: list[tuple[int, RetrievedSource]] = []
    cases: list[tuple[int, RetrievedSource]] = []
    others: list[tuple[int, RetrievedSource]] = []

    for index, src in eligible:
        stype = src.source_type or "web"
        if stype == "indiacode":
            statutes.append((index, src))
        elif stype in ("indiankanoon", "escr"):
            cases.append((index, src))
        else:
            others.append((index, src))

    # If all sources are ungrouped, put them in others so nothing is lost
    if not statutes and not cases:
        others = list(eligible)

    def _entry(index: int, src: RetrievedSource) -> str:
        url = (src.url or "").strip()
        title = (src.title or "Source").strip()
        lbl = citation_label(src, index)  # e.g. [Indian Kanoon:1]
        link = f"[{title}]({url})" if url.startswith("http") else title
        line = f"{lbl} {link}"
        if src.citation:
            line += f" — {src.citation}"
        line += "  [fetched]" if src.fetched else "  [snippet only]"
        return line

    lines: list[str] = []
    if statutes:
        lines.append("**Statutes**")
        lines.extend(_entry(i, s) for i, s in statutes)
        lines.append("")
    if cases:
        lines.append("**Case Law**")
        lines.extend(_entry(i, s) for i, s in cases)
        lines.append("")
    if others:
        lines.append("**Web Sources**")
        lines.extend(_entry(i, s) for i, s in others)
        lines.append("")

    if not lines:
        return report

    # Remove any existing sources/authorities block before re-appending
    cleaned = re.sub(
        r"\n#{1,3}\s*Table of Authorities\s*[\s\S]*?(?=\n## |\Z)",
        "",
        report or "",
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(
        r"\nTable of Authorities\s*[\s\S]*?(?=\n## |\Z)",
        "",
        cleaned,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(
        r"\n### Sources\s*[\s\S]*?(?=\n## |\Z)",
        "",
        cleaned,
        flags=re.IGNORECASE,
    )
    return cleaned.rstrip() + "\n\n## Table of Authorities\n\n" + "\n".join(lines).rstrip()


_REQUIRED_NORMAL_SECTIONS = [
    "Current Legal Position",
    "Next Steps",
    "Suggested Follow-up Queries",
]
_DISCLAIMER_MARKER = "AI-assisted legal research"


def _missing_normal_sections(report: str) -> list[str]:
    """Return the names of required sections absent from *report*.

    Used as a guard before delivery to detect truncated LLM output.
    """
    missing: list[str] = []
    for section in _REQUIRED_NORMAL_SECTIONS:
        if section.lower() not in report.lower():
            missing.append(section)
    if _DISCLAIMER_MARKER.lower() not in report.lower():
        missing.append("Disclaimer")
    return missing


_COMPLETE_ENDINGS: frozenset[str] = frozenset((".", "!", "?", "*", "`", ")", "]"))
_NUMBERED_ITEM_RE = re.compile(r"^\s*(\d+)\.", re.MULTILINE)
_DISCLAIMER_FULL = (
    "\n\n*This is AI-assisted legal research. It does not constitute legal advice. "
    "Verify citations independently and consult a qualified Indian lawyer for advice "
    "specific to your situation.*"
)
_TOA_SPLIT_RE = re.compile(r"\n## Table of Authorities", re.IGNORECASE)


def _fix_numbered_list_gaps(text: str) -> str:
    """Log numbered-list gaps; final stripping/renumbering is done in sanitize_output."""
    lines = text.split("\n")
    prev_num: int | None = None
    for line in lines:
        m = re.match(r"^(\s*)(\d+)\.\s+\S", line)
        if m:
            num = int(m.group(2))
            if prev_num is not None and num > prev_num + 1 and num != 1:
                logger.warning(
                    "_fix_numbered_list_gaps: gap detected between %d and %d",
                    prev_num,
                    num,
                )
            prev_num = num
        elif not line.strip():
            prev_num = None
    return strip_blank_list_items(text)


def _check_numbered_list_content(text: str) -> str:
    """Remove empty or placeholder numbered items and renumber."""
    return strip_blank_list_items(text)


_TRUNCATED_LIST_ITEM_RE = re.compile(r"\d+\.\s+[A-Z][^.!?]*$")


def _is_truncated(text: str) -> bool:
    """Detect likely mid-response truncation (model hit its token ceiling)."""
    text = text.strip()
    if not text:
        return True

    stripped = text.rstrip()
    last_line = stripped.rsplit("\n", 1)[-1].strip()
    ends_cleanly = stripped[-1] in _COMPLETE_ENDINGS
    indicators = (
        # Does not end with terminal punctuation or closing markdown
        not ends_cleanly,
        # Ends mid-markdown bold
        text.count("**") % 2 != 0,
        # Ends mid-table row
        stripped.endswith("|"),
        # Ends with a bare heading marker
        stripped.endswith("#"),
        # Ends mid-citation bracket
        stripped.endswith("(") or stripped.endswith("["),
        # Final line is a numbered item cut mid-sentence
        bool(_TRUNCATED_LIST_ITEM_RE.match(last_line)),
    )
    return any(indicators)


def _extract_last_fragment(text: str) -> str:
    """Extract the last ~200 characters — the actual cut-off point."""
    stripped = text.strip()
    return stripped[-200:] if len(stripped) > 200 else stripped


def _continuation_is_worthwhile(text: str) -> bool:
    """Return False if continuing would likely make the response worse."""
    blank_count = len(
        re.findall(r"\d+\.\s*\[Analysis of this point", text)
    )
    if blank_count >= 1:
        return False
    if "consult a qualified indian lawyer" in text.lower():
        return False
    if text.strip().endswith("|"):
        return False
    if len(text.split()) < 50:
        return False
    return True


def _continuation_is_coherent(original: str, continuation: str) -> bool:
    """Return False if continuation introduces new topics or restarts structure."""
    cont = continuation.strip()
    if not cont:
        return False
    if len(cont.split()) > 150:
        return False
    if re.match(r"^\s*1\.", cont):
        return False
    if re.match(r"^\s*#+\s+[A-Z]", cont):
        return False
    cont_lower = cont.lower()
    if any(
        phrase in cont_lower[:200]
        for phrase in ("furthermore", "additionally", "in addition", "another important")
    ):
        return False
    meta_patterns = (
        "here's the continuation",
        "continuing from",
        "building on the previous",
        "as mentioned above",
    )
    if any(p in cont_lower[:100] for p in meta_patterns):
        return False
    original_headings = set(re.findall(r"^#+\s+(.+)$", original, re.MULTILINE))
    cont_headings = set(re.findall(r"^#+\s+(.+)$", cont, re.MULTILINE))
    if original_headings & cont_headings:
        return False
    return True


def _close_gracefully(text: str) -> str:
    """Close a truncated response without attempting continuation."""
    text = _close_dangling_markdown(text)
    last_period = max(text.rfind("."), text.rfind("!"), text.rfind("?"))
    if last_period > len(text) * 0.7:
        text = text[: last_period + 1]
    if "[Response truncated" not in text:
        text += (
            "\n\n*[Response truncated — query for specific sections in detail.]*"
        )
    if _DISCLAIMER_MARKER.lower() not in text.lower():
        text = text.rstrip() + _DISCLAIMER_FULL
    return text


def should_attempt_continuation(text: str, original_query: str) -> bool:
    """Return False if continuation would violate explicit format instructions."""
    query_lower = (original_query or "").lower()
    for instruction in _EXPLICIT_SHORT_INSTRUCTIONS:
        if instruction in query_lower:
            return False
    return _WORD_LIMIT_RE.search(original_query or "") is None


def _has_hard_short_format_override(query: str) -> bool:
    """True when optional sections would violate an explicit length contract."""
    query_lower = (query or "").lower()
    return (
        any(
            trigger in query_lower
            for trigger in (
                _ONE_LINE_TRIGGERS
                + _YES_NO_TRIGGERS
                + _SHORT_RESPONSE_TRIGGERS
            )
        )
        or _WORD_LIMIT_RE.search(query or "") is not None
    )


def _split_sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.!?])\s+", text.strip()) if s.strip()]


def _without_disclaimer(text: str) -> str:
    """Remove generated disclaimers before applying a hard content limit."""
    kept = [
        line
        for line in text.splitlines()
        if "consult a qualified" not in line.lower()
        and "ai-assisted legal research" not in line.lower()
        and "does not constitute legal advice" not in line.lower()
    ]
    return "\n".join(kept).strip()


def _plain_content_sentences(text: str) -> list[str]:
    """Return substantive sentences without headings or disclaimer text."""
    content = _without_disclaimer(text)
    content = re.sub(r"(?m)^#{1,6}\s+.*$\n?", "", content)
    return _split_sentences(content)


def _enforce_word_limit(text: str, query: str) -> str | None:
    """Cap the complete response at an explicit word limit, if one was requested."""
    match = _WORD_LIMIT_RE.search(query)
    if not match:
        return None

    requested = int(match.group(1))
    if requested <= 0:
        return _SHORT_DISCLAIMER.strip()

    exact_count = bool(re.search(rf"\bin\s+{requested}\s+words?\b", query, re.IGNORECASE))
    total_limit = max(1, int(requested * 1.1)) if exact_count else requested
    disclaimer = _SHORT_DISCLAIMER.strip()
    disclaimer_words = disclaimer.split()
    content_limit = max(1, total_limit - len(disclaimer_words))
    content_words = _without_disclaimer(text).split()

    if len(content_words) > content_limit:
        content = " ".join(content_words[:content_limit]).rstrip(" ,;:-")
        content = _close_dangling_markdown(content)
        if content and content[-1] not in ".!?":
            content += "…"
    else:
        content = " ".join(content_words)

    return content.rstrip() + _SHORT_DISCLAIMER


def enforce_format_instruction(text: str, original_query: str) -> str:
    """Apply deterministic backstops for explicit response-length contracts."""
    query_lower = (original_query or "").lower()
    if not query_lower:
        return text

    for trigger in _ONE_LINE_TRIGGERS:
        if trigger in query_lower:
            sentences = _plain_content_sentences(text)
            first = sentences[0] if sentences else _without_disclaimer(text)
            return first.rstrip() + _SHORT_DISCLAIMER

    for trigger in _YES_NO_TRIGGERS:
        if trigger in query_lower:
            lines = _without_disclaimer(text).splitlines()
            first_substantive = next(
                (ln for ln in lines if ln.strip() and not ln.strip().startswith("#")),
                text.strip()[:200],
            )
            content_sentences = _split_sentences(first_substantive)
            answer = " ".join(content_sentences[:2]) if content_sentences else first_substantive
            return answer.rstrip() + _SHORT_DISCLAIMER

    limited = _enforce_word_limit(text, original_query)
    if limited is not None:
        return limited

    if any(trigger in query_lower for trigger in _SHORT_RESPONSE_TRIGGERS):
        sentences = _plain_content_sentences(text)
        answer = " ".join(sentences[:3]) if sentences else _without_disclaimer(text)
        return answer.rstrip() + _SHORT_DISCLAIMER

    return text


_PERSONA_LINE_RE = re.compile(r"^PERSONA REQUESTED:\s*(.+)$", re.MULTILINE | re.IGNORECASE)
_VALID_PERSONAS = frozenset({"judge", "lawyer", "layperson", "law_student", "regulator"})


def _persona_from_brief(brief: str) -> str:
    match = _PERSONA_LINE_RE.search(brief or "")
    if not match:
        return ""
    persona = match.group(1).strip().lower()
    return persona if persona in _VALID_PERSONAS else ""


def _append_persona_to_brief(brief: str, persona: str) -> str:
    if not persona or persona not in _VALID_PERSONAS:
        return brief
    if _persona_from_brief(brief):
        return brief
    return brief.rstrip() + f"\nPERSONA REQUESTED: {persona}"


def _resolve_active_persona(state: AgentState, query: str) -> str:
    """Carry forward persona unless user explicitly switches or starts unrelated topic."""
    detected = (state.get("active_persona") or "").strip().lower()
    prior_brief = state.get("research_brief") or ""
    from_brief = _persona_from_brief(prior_brief)
    persona = detected or from_brief
    query_lower = (query or "").lower()
    switch_triggers = (
        "explain simply",
        "as a judge",
        "as my lawyer",
        "as a law student",
        "as a compliance",
        "in plain english",
        "for a non-lawyer",
    )
    for trigger in switch_triggers:
        if trigger in query_lower:
            for p in _VALID_PERSONAS:
                if p.replace("_", " ") in query_lower or p in query_lower:
                    return p
    if is_self_contained_new_topic(query) and not persona:
        return ""
    return persona


def _output_contract_from_query(query: str) -> tuple[str, str]:
    """Derive the fallback brief's output contract from the current user message."""
    query_lower = (query or "").lower()
    if any(trigger in query_lower for trigger in _ONE_LINE_TRIGGERS):
        return "one_line", query.strip()
    if any(trigger in query_lower for trigger in _YES_NO_TRIGGERS):
        return "yes_no", query.strip()
    if is_draft_request(query):
        return _draft_contract_from_query(query), query.strip()
    word_limit = _WORD_LIMIT_RE.search(query or "")
    if word_limit:
        return f"max_words:{word_limit.group(1)}", word_limit.group(0)
    if any(trigger in query_lower for trigger in _SHORT_RESPONSE_TRIGGERS):
        return "short", query.strip()
    if any(trigger in query_lower for trigger in ("table format", "in a table", "matrix")):
        return "table", query.strip()
    if any(trigger in query_lower for trigger in ("bullet points only", "in bullets")):
        return "bullets", query.strip()
    if any(trigger in query_lower for trigger in ("step by step", "numbered steps", "action plan")):
        return "steps", query.strip()
    if any(trigger in query_lower for trigger in ("memo format", "legal opinion")):
        return "memo", query.strip()
    if any(
        trigger in query_lower
        for trigger in ("in detail", "in depth", "detailed", "comprehensive", "exhaustive", "long answer")
    ):
        return "long", query.strip()
    return "default", "none"


_DRAFT_CLAUSE_TRIGGERS = (
    "draft a clause",
    "draft an ",
    "draft the clause",
    "sample wording",
    "sample clause",
    "draft language",
    "write a clause",
    "prepare a clause",
    "indemnification clause",
    "indemnity clause",
    "force majeure clause",
    "non-compete clause",
    "confidentiality clause",
)

_DRAFT_CHECKLIST_TRIGGERS = (
    "checklist",
    "due diligence list",
    "dd checklist",
    "diligence checklist",
    "list of items to check",
)


def is_draft_request(query: str) -> bool:
    """True when the user asked for a draft artifact (clause/checklist), not analysis."""
    q = (query or "").lower()
    if any(t in q for t in _DRAFT_CHECKLIST_TRIGGERS):
        return True
    if any(t in q for t in _DRAFT_CLAUSE_TRIGGERS):
        return True
    if re.search(r"\bdraft\b.+\b(clause|agreement|checklist|wording)\b", q):
        return True
    return False


def _draft_contract_from_query(query: str) -> str:
    q = (query or "").lower()
    if any(t in q for t in _DRAFT_CHECKLIST_TRIGGERS):
        return "checklist"
    return "draft_clause"


def validate_draft_deliverable(query: str, content: str) -> bool:
    """True when the answer contains an actual draft artifact, not a pure memo."""
    if not is_draft_request(query):
        return True
    text = content or ""
    if not text.strip():
        return False
    q = (query or "").lower()
    if any(t in q for t in _DRAFT_CHECKLIST_TRIGGERS) or "checklist" in q:
        items = re.findall(r"(?m)^\s*(?:\d+[\.\)]\s+|[-*]\s+)\S+", text)
        return len(items) >= 5
    # Clause markers: operative shall-language or quoted draft block
    clause_markers = (
        r"\bshall\s+(?:indemnify|pay|notify|provide|not)\b",
        r"\bparty\s+[ab]\b",
        r"```",
        r"(?m)^\"{3,}",
        r"\bindemnif(?:y|ies|ication)\b.+\bshall\b",
        r"\bforce\s+majeure\b.+\bshall\b",
    )
    return any(re.search(p, text, re.IGNORECASE | re.DOTALL) for p in clause_markers)


_DRAFT_ANSWER_PROMPT = """\
You are Nyaya AI drafting an Indian legal document artifact. You are not a lawyer.

Research brief:
{brief}

Retrieved sources and findings:
{findings}

Date: {date}

TASK TYPE: DRAFT — not analysis.
The user asked for a produceable document (clause text or checklist), NOT a legal memo.

MANDATORY OUTPUT RULES:
1. Lead with the draft artifact itself (clause wording OR numbered checklist items).
2. If drafting a clause: produce complete operative clause language a lawyer could paste
   into an agreement. Use clear "shall" / "Party A / Party B" structure.
3. If drafting a checklist: produce at least 8 numbered actionable items, each a concrete
   diligence/compliance step. No memo section headers.
4. Optionally add at most 2 short notes AFTER the draft (assumptions / verify points).
5. FORBIDDEN: "## Direct Answer", "## Next Steps", "## Key Authorities", "## Analysis",
   Topic Snapshot, Table of Authorities, doctrine-only discussion without draft text.
6. End with: This is AI-assisted legal research — consult a qualified Indian lawyer
   before using this draft in a real transaction.

If sources are thin, still produce a grounded draft with "[verify against governing law]"
markers — never refuse by writing only analysis.
"""


def _intent_from_query(query: str) -> str:
    """Best-effort intent label for isolated fallback briefs."""
    query_lower = (query or "").lower()
    if is_draft_request(query):
        if any(t in query_lower for t in _DRAFT_CHECKLIST_TRIGGERS):
            return "draft_checklist"
        return "draft_clause"
    if any(trigger in query_lower for trigger in _YES_NO_TRIGGERS):
        return "yes_no"
    if any(trigger in query_lower for trigger in ("compare", "difference between", " versus ", " vs ")):
        return "compare"
    if any(trigger in query_lower for trigger in ("how do i", "how to", "procedure", "steps")):
        return "procedure"
    if any(trigger in query_lower for trigger in ("current status", "latest", "in force")):
        return "current_status"
    if any(trigger in query_lower for trigger in ("what is", "define", "meaning of")):
        return "define"
    return "explain"


def _build_isolated_brief(query: str, persona: str = "") -> str:
    output_contract, format_override = _output_contract_from_query(query)
    lines = [
        "RETRIEVAL_MODE: 1",
        f"USER_INTENT: {_intent_from_query(query)}",
        f"OUTPUT_CONTRACT: {output_contract}",
        f"FORMAT_OVERRIDE: {format_override}",
        f"ANSWERING: {query.strip()}",
        "IN CONTEXT OF: none — isolated regeneration for topic mismatch",
        f"NOT ANSWERING: any prior conversation topic unrelated to {query.strip()}",
    ]
    if persona:
        lines.append(f"PERSONA REQUESTED: {persona}")
    return "\n".join(lines)


async def _regenerate_isolated_answer(
    query: str,
    persona: str = "",
    *,
    substantive: bool = False,
    findings: str = "",
) -> str:
    """Regenerate once using only the current query (no conversation-derived brief).

    When real search findings exist (``[Search:]`` snippet blocks), pass them in
    so the fallback grounds on live snippets instead of pure training memory.
    """
    brief = _build_isolated_brief(query, persona)
    if substantive:
        prompt = _ANSWER_PROMPT.format(
            brief=brief,
            findings=findings.strip()
            or (
                "No sources retrieved. Answer from established Indian legal knowledge only. "
                "Mark all specific citations as unverified."
            ),
            source_registry="(none — knowledge-only fallback)",
            date=get_today_str(),
            topic_checklist="",
        )
        model = _get_answer_model(3)
    else:
        prompt = _MODE1_ANSWER_PROMPT.format(brief=brief, date=get_today_str())
        model = _get_answer_model_mode1()
    try:
        response = await ainvoke_with_retry(model, [HumanMessage(content=prompt)])
        return str(getattr(response, "content", "") or "").strip()
    except Exception as exc:  # noqa: BLE001
        logger.warning("isolated regeneration failed: %s", exc)
        return ""


async def _repair_list_if_needed(content: str) -> str:
    if not numbered_list_has_problems(content):
        return content
    logger.warning("numbered list problems detected — running list-repair pass")
    try:
        response = await ainvoke_with_retry(
            _get_answer_model_mode1(),
            [HumanMessage(content=LIST_REPAIR_PROMPT.format(content=content))],
        )
        repaired = str(getattr(response, "content", "") or "").strip()
        return repaired or content
    except Exception as exc:  # noqa: BLE001
        logger.warning("list repair pass failed: %s", exc)
        return strip_blank_list_items(content)


async def _repair_content_gaps_if_needed(content: str) -> str:
    gaps = detect_content_gaps(content)
    if not gaps:
        return content
    logger.warning("content gaps detected: %s", gaps[:3])
    try:
        response = await ainvoke_with_retry(
            _get_answer_model_mode1(),
            [
                HumanMessage(
                    content=CONTENT_GAP_REPAIR_PROMPT.format(
                        gaps="\n".join(f"- {g}" for g in gaps[:8]),
                        content=content,
                    )
                )
            ],
        )
        repaired = str(getattr(response, "content", "") or "").strip()
        return repaired or content
    except Exception as exc:  # noqa: BLE001
        logger.warning("content gap repair failed: %s", exc)
        return content


async def _finalize_normal_answer(
    content: str,
    *,
    query: str,
    brief: str,
    user_query: str,
    citable: list[RetrievedSource] | None = None,
    allow_regenerate: bool = True,
) -> str:
    """Apply topic validation, citation scope, list/gap repair, and sanitization."""
    if not content:
        return content

    persona = _persona_from_brief(brief)
    if allow_regenerate and not validate_response_matches_query(query, content):
        regenerated = await _regenerate_isolated_answer(query, persona)
        if regenerated:
            content = regenerated

    content = strip_fabricated_institutions(content)
    content = ensure_quote_honesty_label(query, content)
    content = await _repair_list_if_needed(content)
    content = await _repair_content_gaps_if_needed(content)

    if citable is not None:
        content = _flag_foreign_law(content, citable)

    content = _sanitize_response(content)
    from deep_research_from_scratch.citation_assembly import assemble_citations

    content = assemble_citations(
        content,
        citable or [],
        query=user_query or query,
        brief=brief,
        retrieval_mode=1,
        skip_toa=_has_hard_short_format_override(user_query or query),
    )
    content = _fix_numbered_list_gaps(content)
    content = _check_numbered_list_content(content)
    content = _apply_truncation_guard(content)
    content = enforce_format_instruction(content, user_query)
    return content


def _close_dangling_markdown(text: str) -> str:
    """Close unbalanced ** / * so a cut-off response still renders cleanly."""
    if text.count("**") % 2 != 0:
        text += "**"
    if text.replace("**", "").count("*") % 2 != 0:
        text += "*"
    return text


def _apply_truncation_guard(text: str) -> str:
    """Close markdown, append truncation notice, and enforce disclaimer.

    Checks:
    1. Dangling markdown — unbalanced ** or * closed so rendering survives.
    2. Mid-sentence truncation — last prose char is not sentence-ending punctuation.
    3. Numbered list gap — e.g. items 1, 2, 4 with 3 missing.
    4. Disclaimer presence — appends standard disclaimer if absent.
    """
    if not text:
        return text

    text = _close_dangling_markdown(text)

    toa_match = _TOA_SPLIT_RE.search(text)
    prose = text[: toa_match.start()] if toa_match else text
    prose_stripped = prose.rstrip()

    # 1. Mid-sentence truncation
    if prose_stripped and prose_stripped[-1] not in _COMPLETE_ENDINGS:
        if "[Response truncated" not in text:
            text = text.rstrip() + (
                '\n\n*[Response truncated — please ask "continue" for the remainder.]*'
            )
            # Re-derive prose/footer after appending
            toa_match = _TOA_SPLIT_RE.search(text)
            prose = text[: toa_match.start()] if toa_match else text

    # 2. Numbered list gap check
    nums = [int(m.group(1)) for m in _NUMBERED_ITEM_RE.finditer(prose)]
    if len(nums) >= 3:
        for i in range(len(nums) - 1):
            if nums[i + 1] - nums[i] > 1:
                if "[Response truncated" not in text and "[Response may be incomplete" not in text:
                    text = text.rstrip() + (
                        "\n\n*[Response may be incomplete — numbered list has gaps. "
                        'Ask "continue" if needed.]*'
                    )
                break

    # 3. Disclaimer enforcement
    if _DISCLAIMER_MARKER.lower() not in text.lower():
        toa_match = _TOA_SPLIT_RE.search(text)
        if toa_match:
            text = text[: toa_match.start()] + _DISCLAIMER_FULL + "\n" + text[toa_match.start() :]
        else:
            text = text.rstrip() + _DISCLAIMER_FULL

    return text


def _mark_unverified_case_names(content: str, citable: list[RetrievedSource]) -> str:
    """Append a warning block for case names cited but not found in any source excerpt.

    Uses extract_case_names() to detect "X v Y" patterns in the LLM output, then
    checks each against the corpus of source titles, citations, and excerpts.
    Names not found in any retrieved text are flagged — they may be hallucinated.
    """
    cited_names = extract_case_names(content)
    if not cited_names:
        return content

    corpus = " ".join(
        f"{src.title} {src.citation or ''} {src.excerpt}"
        for src in citable
    ).upper()

    unverified: list[str] = []
    for name in cited_names:
        # Split on " V " (normalised by extract_case_names) and check both parties
        parts = name.split(" V ")
        if len(parts) >= 2:
            p1 = parts[0].strip()
            p2 = " V ".join(parts[1:]).strip()
            if p1 not in corpus and p2 not in corpus:
                unverified.append(name)
        elif name not in corpus:
            unverified.append(name)

    if not unverified:
        return content

    joined = "; ".join(f"*{n.title()}*" for n in unverified)
    warning = (
        "\n\n> **Citation Warning — Unverified Case Names**: The following "
        f"case name(s) do not appear in the retrieved sources and may be "
        f"hallucinated. Independently verify before relying on them: {joined}"
    )
    return content + warning


# ── Improvement 1: Statute section verification ────────────────────────────────
#
# Statute sections are high-stakes: a wrong section number (e.g. quoting IPC
# numbering for a BNS provision) is a silent factual error that survives all
# prompt-level guards. This check catches citations that name a section number
# against an [India Code:N] source but where that number is absent from the
# fetched excerpt — flagging potential hallucinations or transposition errors.

_STATUTE_SECTION_RE = re.compile(
    r"\b(?:section|§|s\.)\s*(\d+[A-Za-z]*(?:\([a-z0-9]+\))?)\b",
    re.IGNORECASE,
)

_INDIA_CODE_CITE_RE = re.compile(r"\[India\s+Code:\d+\]", re.IGNORECASE)


def _verify_statute_sections(content: str, citable: list[RetrievedSource]) -> str:
    """Append a warning for any statute section number claimed in an [India Code:N]
    sentence that cannot be found in the fetched excerpt of any India Code source."""
    indiacode_fetched = [
        s for s in citable
        if s.source_type == "indiacode" and s.fetched and s.excerpt
    ]
    if not indiacode_fetched:
        return content

    # Verified sections = section numbers that physically appear in the fetched text
    verified_corpus = " ".join(s.excerpt for s in indiacode_fetched).upper()

    unverified: list[str] = []
    for sentence in re.split(r"(?<=[.!?])\s+", content):
        if not _INDIA_CODE_CITE_RE.search(sentence):
            continue
        for sec_num in _STATUTE_SECTION_RE.findall(sentence):
            sec = sec_num.upper().strip()
            if sec in unverified:
                continue
            found = any(
                pat in verified_corpus
                for pat in (f"SECTION {sec}", f"§ {sec}", f"§{sec}")
            )
            if not found:
                unverified.append(sec)

    if not unverified:
        return content

    joined = ", ".join(f"§{n}" for n in unverified)
    return content + (
        "\n\n> **Statute Verification Warning**: The following section number(s) appear in "
        "India Code citations but were not confirmed in the fetched statute text — "
        f"{joined}. Verify the exact text at indiacode.nic.in before relying on these references."
    )


# ── Improvement 2: Fabricated-citation and hedging detection ──────────────────
#
# The LLM can silently hallucinate reporter citations (e.g. "2024 INSC 99") that
# look real but never appeared in any retrieved source. Separately, when several
# primary sources ARE fetched, uncertainty language ("unclear", "unsettled") in
# the answer understates the evidence — the LLM is hedging where the sources
# don't justify it. Both patterns are caught here with zero additional API calls.


def _normal_deterministic_checks(
    content: str,
    findings: str,
    citable: list[RetrievedSource],
) -> dict:
    """Detect fabricated reporter citations and unjustified hedging in the answer.

    Builds a combined corpus from the retrieved findings text plus every source
    excerpt, then checks:
    - Reporter citations (INSC, SCC, AIR …) in the answer absent from that corpus
    - Uncertainty phrases used when ≥2 primary sources were fetched
    """
    # Combine retrieved text + source excerpts so truncation doesn't cause false positives
    corpus = findings or ""
    for src in citable:
        corpus += f"\n{src.title} {src.citation or ''} {src.excerpt}"
    corpus_norm = corpus.upper()

    report_citations = extract_citations(content)
    fabricated = [c for c in report_citations if c not in corpus_norm]

    fetched_count = sum(1 for s in citable if s.fetched)
    hedged = fetched_count >= 2 and bool(
        re.search(
            r"\b("
            r"unsettled"
            r"|unclear"
            r"|ambiguous"
            r"|no (?:direct )?cases? found"
            r"|not established"
            r"|no clear (?:authority|answer|law)"
            r"|cannot be (?:definitively )?determined"
            r"|conflicting views"
            r"|no binding precedent"
            r")\b",
            content,
            re.IGNORECASE,
        )
    )

    return {
        "passed": not fabricated and not hedged,
        "fabricated": fabricated,
        "hedged_despite_sources": hedged,
        "fetched_count": fetched_count,
    }


# ── Improvement 3: Verification caveats block ─────────────────────────────────
#
# Deterministic-check findings are internal QA signals: they go to logs and to
# run_post_write_validation, never into the user-visible answer. Unverified case
# names are already flagged inline by _mark_unverified_case_names, and appending
# self-referential "verification notes" reads as the system reviewing its own
# answer in front of the user.


def _log_normal_caveats(det: dict) -> None:
    """Log deterministic-check findings; never surface them in user output."""
    if det.get("fabricated"):
        logger.warning(
            "normal answer: unverified reporter citations absent from retrieved sources: %s",
            "; ".join(det["fabricated"]),
        )
    if det.get("hedged_despite_sources"):
        logger.warning(
            "normal answer: hedged language despite %s fetched primary source(s)",
            det.get("fetched_count", 0),
        )


# ── Node: write_normal_research_brief — concise brief for quick answers ────────


def write_normal_research_brief(state: AgentState, config: RunnableConfig) -> dict:
    """Transform the user query into a short research brief (not a full memo plan)."""
    structured_output_model = apply_structured_output(_get_brief_model(), ResearchQuestion)

    latest_user_text = ""
    for msg in reversed(state.get("messages", [])):
        if isinstance(msg, HumanMessage) and isinstance(msg.content, str):
            latest_user_text = msg.content
            break

    # Scope group is opened in load_memory; continue it instead of re-opening
    # (which resets the UI timer and keeps "Understanding your query" visible).
    emit_think_step("scope", "Reviewing conversation context")

    isolate_turn = bool(state.get("isolate_turn"))
    if isolate_turn and latest_user_text:
        messages_for_brief = f"Human: {latest_user_text}"
    else:
        messages_for_brief = get_buffer_string(state.get("messages", []))

    try:
        response = invoke_with_retry(
            structured_output_model,
            [
                HumanMessage(
                    content=transform_messages_into_normal_research_topic_prompt.format(
                        messages=messages_for_brief,
                        date=get_today_str(),
                        current_query=latest_user_text or "(see conversation history)",
                    )
                )
            ],
        )
    except Exception as exc:  # noqa: BLE001
        logger.error("write_normal_research_brief failed: %s", exc, exc_info=True)
        response = None

    group_end("scope", "Research brief ready")

    if response is None:
        brief_text = f"Research query: {latest_user_text or '(see conversation history)'}"
    elif isinstance(response, dict):
        brief_text = str(response.get("research_brief") or "").strip()
    else:
        brief_text = str(getattr(response, "research_brief", "") or "").strip()

    if not brief_text:
        brief_text = f"Research query: {latest_user_text or '(see conversation history)'}"
    brief_text = enforce_new_topic_brief(brief_text, latest_user_text)
    brief_text = append_topic_isolation_to_brief(
        brief_text,
        [] if isolate_turn else state.get("messages", []),
        isolate_turn=isolate_turn,
        query=latest_user_text,
    )
    brief_text = append_myth_correction_to_brief(brief_text, latest_user_text)
    persona = _resolve_active_persona(state, latest_user_text)
    if persona:
        brief_text = _append_persona_to_brief(brief_text, persona)
    retrieval_mode = resolve_retrieval_mode(brief_text, latest_user_text)

    # Temporal applicable-law guidance (IPC/CrPC/IEA ↔ BNS/BNSS/BSA). Appended
    # after retrieval-mode resolution so the guidance text cannot shift the
    # parsed mode. Deterministic — no LLM call.
    applicable_laws = None
    try:
        resolved = state.get("resolved_entity")
        event_date = extract_event_date(brief_text, latest_user_text, resolved)
        domain = getattr(resolved, "domain", None) or "criminal"
        applicable_laws = select_applicable_law(event_date, domain)
        law_guidance = format_law_guidance(applicable_laws, latest_user_text)
        if law_guidance:
            brief_text = f"{brief_text}\n\n{law_guidance}"
    except Exception:  # noqa: BLE001
        logger.warning("temporal law guidance failed", exc_info=True)

    try:
        from deep_research_from_scratch.context_audit import log_context_before_generation

        log_context_before_generation(
            stage="write_normal_research_brief",
            query=latest_user_text,
            conversation_id=get_session_id(config),
            conversation_history=state.get("messages", []),
            full_prompt=brief_text,
            extra={"isolate_turn": isolate_turn, "retrieval_mode": retrieval_mode},
        )
    except Exception:  # noqa: BLE001
        pass

    return {
        "research_brief": brief_text,
        "retrieval_mode": retrieval_mode,
        "applicable_laws": applicable_laws,
        "active_persona": persona or state.get("active_persona") or "",
        "supervisor_messages": [HumanMessage(content=f"{brief_text}.")],
        "turn_retrieved_sources": [],
        "turn_notes": "",
        "isolate_turn": isolate_turn,
        "topic_lock": state.get("topic_lock") or "",
    }


# ── Node: normal_researcher — 2-3 round search + fetch loop ───────────────────


async def normal_researcher(state: AgentState, config: RunnableConfig) -> dict:
    """Lightweight retrieval loop — search + fetch rounds using async MCP client."""
    brief = state.get("research_brief") or ""
    if not brief:
        for msg in reversed(state.get("messages", [])):
            if getattr(msg, "type", None) == "human":
                brief = str(getattr(msg, "content", ""))
                break

    retrieval_mode = state.get("retrieval_mode") or resolve_retrieval_mode(
        brief, _latest_user_query(state)
    )
    if retrieval_mode == 2:
        max_queries = app_config.NORMAL_MODE2_MAX_SEARCH_QUERIES
        max_fetches = app_config.NORMAL_MODE2_MAX_FETCHES
    else:
        max_queries = app_config.NORMAL_MAX_SEARCH_QUERIES
        max_fetches = app_config.NORMAL_MAX_FETCHES
    results_per_query = app_config.NORMAL_RESULTS_PER_QUERY
    tenant_id = (config.get("configurable") or {}).get("tenant_id")

    # 1. Plan search queries via LLM
    planner_prompt = _PLANNER_PROMPT.format(
        max_queries=max_queries,
        brief=brief,
        date=get_today_str(),
    )
    planner_response = await ainvoke_with_retry(
        _get_search_model(),
        [HumanMessage(content=planner_prompt)],
    )
    raw_queries = str(getattr(planner_response, "content", "") or "").strip()
    llm_queries = [q.strip() for q in raw_queries.splitlines() if q.strip()]
    queries = _build_normal_search_queries(
        state,
        llm_queries=llm_queries,
        brief=brief,
        max_queries=max_queries,
    )

    # Citation path — when the user cites a specific provision, deterministic
    # bare-act queries run first and ride on top of the cap so the planner's
    # queries still get their slots.
    user_query_text = _latest_user_query(state)
    statute_ref = parse_statute_reference(user_query_text) or parse_statute_reference(brief)
    citation_queries = build_citation_path_queries(user_query_text, brief)
    if citation_queries:
        lowered = {q.lower() for q in citation_queries}
        queries = citation_queries + [q for q in queries if q.lower() not in lowered]
        logger.info("normal_researcher citation path active: %s", citation_queries)
    try:
        from deep_research_from_scratch.context_audit import log_context_before_generation

        log_context_before_generation(
            stage="normal_researcher_planned_queries",
            query=_latest_user_query(state),
            conversation_id=get_session_id(config),
            full_prompt=brief,
            extra={
                "planned_queries": queries[:10],
                "isolate_turn": bool(state.get("isolate_turn")),
                "retrieval_mode": retrieval_mode,
            },
        )
    except Exception:  # noqa: BLE001
        pass
    if not queries:
        queries = [brief[:300] or _latest_user_query(state)[:300] or "site:indiankanoon.org India law"]

    emit_think_step("search_web", "Planning search queries")

    # 2. Execute searches and fetch top results asynchronously
    client = get_retrieval_client()
    all_snippets: list[str] = []
    sources: list[RetrievedSource] = []
    fetched_urls: set[str] = set()
    fetch_count = 0
    fetch_attempts = 0
    blocked_hosts: dict[str, int] = {}

    def _host_of(url: str) -> str:
        from urllib.parse import urlparse

        return urlparse(url or "").netloc.lower()

    def _fetch_rank(src: RetrievedSource) -> tuple:
        url_lower = (src.url or "").lower()
        is_search = 1 if _is_search_page(src.url) else 0
        # When the query cites a specific provision, the official bare-act
        # page is the single most important fetch — rank it first.
        is_bare_act = 0 if (statute_ref and "indiacode.nic.in" in url_lower) else 1
        is_sc = 0 if any(d in url_lower for d in (
            "digiscr.sci.gov.in", "main.sci.gov.in", "sci.gov.in"
        )) else 1
        tier_rank = {"primary": 0, "secondary": 1, "unknown": 2}.get(
            src.authority_tier, 2
        )
        return (is_search, is_bare_act, is_sc, tier_rank)

    def _select_fetch_candidates(
        candidates: list[RetrievedSource], *, limit: int
    ) -> list[RetrievedSource]:
        """Reserve the top-ranked unfetched URLs against the global fetch budget."""
        nonlocal fetch_count, fetch_attempts
        selected: list[RetrievedSource] = []
        # limit counts NEW picks: already-fetched/blocked candidates must not
        # consume slots, or duplicate high-ranked URLs starve later waves.
        for src in sorted(candidates, key=_fetch_rank):
            if len(selected) >= limit:
                break
            # fetch_count is refunded when a fetch comes back blocked/thin so a
            # retry wave can try the next candidate; fetch_attempts is the hard
            # ceiling that keeps the refund loop bounded.
            if fetch_count >= max_fetches or fetch_attempts >= 2 * max_fetches:
                break
            url = src.url or ""
            if not url or url in fetched_urls:
                continue
            if blocked_hosts.get(_host_of(url), 0) >= 2:
                # This host keeps serving bot walls this run — don't burn more
                # budget on it; the next-ranked candidate may actually load.
                continue
            fetched_urls.add(url)
            fetch_count += 1
            fetch_attempts += 1
            selected.append(src)
        return selected

    fetch_semaphore = asyncio.Semaphore(max(1, app_config.NORMAL_FETCH_CONCURRENCY))

    async def _fetch_one(
        src: RetrievedSource,
    ) -> tuple[str | None, RetrievedSource | None]:
        url = src.url or ""
        async with fetch_semaphore:
            emit_crawl_status(url)
            try:
                data = await client.fetch(url=url)
            except Exception as exc:  # noqa: BLE001
                logger.debug("normal_researcher fetch failed url=%r: %s", url[:120], exc)
                return None, None
        fetched_src = source_from_fetch(url, data, app_config.FETCH_MAX_CHARS)
        # Only surface content the registry accepted as genuinely fetched —
        # thin/bot-blocked stubs must not reach the writer as source material.
        snippet = None
        if fetched_src is not None and fetched_src.fetched:
            full_text = format_fetch_result(data, url)
            if full_text:
                snippet = f"[Fetched: {url}]\n{full_text[:3000]}"
        return snippet, fetched_src

    async def _fetch_batch(selected: list[RetrievedSource]) -> int:
        """Fetch the selected URLs concurrently; return the number that yielded
        real content. Blocked/thin fetches refund their budget slot and mark
        their host so later waves route around it."""
        nonlocal fetch_count
        if not selected:
            return 0
        succeeded = 0
        outcomes = await asyncio.gather(*(_fetch_one(src) for src in selected))
        for picked, (snippet, fetched_src) in zip(selected, outcomes):
            if snippet:
                all_snippets.append(snippet)
            if fetched_src is not None:
                sources.append(fetched_src)
            if fetched_src is not None and fetched_src.fetched:
                succeeded += 1
            else:
                host = _host_of(picked.url or "")
                if host:
                    blocked_hosts[host] = blocked_hosts.get(host, 0) + 1
                fetch_count = max(0, fetch_count - 1)
        return succeeded

    _SITE_FILTER_RE = re.compile(r"site:\S+\s*")
    broadened_seen: set[str] = set()

    async def _run_search(query: str) -> tuple[str, list[Any], str | None]:
        emit_search_status(query)
        try:
            hits = await client.search(
                query=query,
                search_type="all",
                max_results=results_per_query,
                tenant_id=tenant_id,
            )
            if not hits and "site:" in query:
                # Priority-site query came up empty — retry the same terms on
                # the open web so the answer can come from wherever it lives.
                # Dedupe: several site: queries often strip to the same terms.
                broadened = _SITE_FILTER_RE.sub("", query).strip()
                if broadened in broadened_seen:
                    broadened = ""
                if broadened:
                    broadened_seen.add(broadened)
                    logger.info(
                        "normal_researcher site-restricted search empty, broadening query=%r",
                        broadened[:120],
                    )
                    emit_search_status(broadened)
                    hits = await client.search(
                        query=broadened,
                        search_type="all",
                        max_results=results_per_query,
                        tenant_id=tenant_id,
                    )
            return query, hits, None
        except Exception as exc:  # noqa: BLE001
            logger.warning("normal_researcher search failed query=%r: %s", query[:120], exc)
            return query, [], str(exc)

    search_outcomes = await asyncio.gather(*[_run_search(q) for q in queries])
    retrieval_rounds = 1

    fetch_selected: list[RetrievedSource] = []
    search_candidates: list[RetrievedSource] = []
    for query, hits, search_error in search_outcomes:
        if search_error:
            all_snippets.append(f"[Search: {query}]\nSearch failed: {search_error}")

        snippet_text = format_retrieval_results(hits)
        if snippet_text:
            all_snippets.append(f"[Search: {query}]\n{snippet_text}")

        new_sources = sources_from_search_hits(hits)
        sources.extend(new_sources)
        search_candidates.extend(new_sources)
        fetch_selected.extend(_select_fetch_candidates(new_sources, limit=2))

    # One concurrent fetch wave for all queries' picks — fetching one URL at a
    # time was the dominant retrieval cost (up to max_fetches × 5-20s serial).
    fetched_ok = await _fetch_batch(fetch_selected)

    # Second wave: the first picks were bot-blocked or thin (their budget was
    # refunded), so try the next-ranked candidates, skipping blocked hosts.
    if fetched_ok == 0 and search_candidates:
        retry_selected = _select_fetch_candidates(
            search_candidates, limit=max_fetches
        )
        if retry_selected:
            await _fetch_batch(retry_selected)

    # Retry with entity/user fallbacks when every search returned nothing citable.
    if not sources and retrieval_mode != 2:
        entity_name, entity_terms = _resolved_entity_fields(state)
        fallback_queries = [
            f"site:indiankanoon.org {entity_name}" if entity_name else "",
            *(f"site:indiankanoon.org {term}" for term in entity_terms),
            f"site:indiankanoon.org {_latest_user_query(state)}",
        ]
        for query in fallback_queries:
            q = query.strip()
            if not q:
                continue
            retrieval_rounds += 1
            emit_search_status(q)
            try:
                hits = await client.search(
                    query=q,
                    search_type="all",
                    max_results=results_per_query,
                    tenant_id=tenant_id,
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("normal_researcher fallback search failed query=%r: %s", q[:120], exc)
                hits = []
            snippet_text = format_retrieval_results(hits)
            if snippet_text:
                all_snippets.append(f"[Fallback search: {q}]\n{snippet_text}")
            new_sources = sources_from_search_hits(hits)
            sources.extend(new_sources)
            await _fetch_batch(
                _select_fetch_candidates(new_sources, limit=max_fetches)
            )
            if sources:
                break

    # Mandatory leading-case gap-fill when topic seeds are missing from corpus.
    from deep_research_from_scratch.leading_case_validation import (
        gapfill_search_queries,
        needs_leading_case_gapfill,
    )

    user_q = _latest_user_query(state)
    if user_q and needs_leading_case_gapfill(user_q, sources):
        gap_queries = gapfill_search_queries(user_q)[:3]
        for gq in gap_queries:
            retrieval_rounds += 1
            emit_search_status(gq)
            try:
                hits = await client.search(query=gq, max_results=5)
            except Exception as exc:  # noqa: BLE001
                logger.warning("leading-case gap-fill search failed: %s", exc)
                continue
            snippet_text = format_retrieval_results(hits)
            if snippet_text:
                all_snippets.append(f"[Leading-case gap-fill: {gq}]\n{snippet_text}")
            new_sources = sources_from_search_hits(hits)
            sources.extend(new_sources)
            await _fetch_batch(_select_fetch_candidates(new_sources, limit=2))
            if not needs_leading_case_gapfill(user_q, sources):
                break

    findings = "\n\n".join(all_snippets) if all_snippets else "No sources retrieved."

    # Deduplicate by normalised URL so each source appears exactly once
    sources = merge_retrieved_sources(sources, [])

    end_search_group()

    return {
        "notes": [findings],
        "raw_notes": [findings],
        "retrieved_sources": sources,
        "turn_retrieved_sources": sources,
        "turn_notes": findings,
        "retrieval_round_count": retrieval_rounds,
    }


# ── Node: generate_normal_answer ───────────────────────────────────────────────


async def generate_normal_answer(state: AgentState, config: RunnableConfig) -> dict:
    """Draft a concise answer from normal research findings."""
    group_start("analyze", "Analyzing findings", "analyze")
    emit_think_step("analyze", "Reviewing retrieved sources")

    brief = state.get("research_brief") or ""

    # PERSONA_SWITCH / REFORMAT bypass — re-present existing conversation content,
    # skip the source pipeline entirely (no re-research).
    is_reformat = "TURN_TYPE: REFORMAT" in brief
    if "TURN_TYPE: PERSONA_SWITCH" in brief or is_reformat:
        prior_summary_line = next(
            (ln for ln in brief.splitlines() if ln.startswith("PRIOR CONTENT SUMMARY:")), ""
        )
        prior_summary = prior_summary_line.replace("PRIOR CONTENT SUMMARY:", "").strip()

        # Use the last AI message for full fidelity; fall back to brief summary
        last_ai_content = ""
        for msg in reversed(state.get("messages", [])):
            if isinstance(msg, AIMessage) and isinstance(msg.content, str):
                last_ai_content = msg.content
                break
        prior_content = last_ai_content or prior_summary or "No prior content available."

        if is_reformat:
            format_line = next(
                (ln for ln in brief.splitlines() if ln.startswith("TARGET FORMAT:")), ""
            )
            target_format = format_line.replace("TARGET FORMAT:", "").strip() or "short"
            reframe_prompt = _REFORMAT_PROMPT.format(
                target_format=target_format,
                prior_content=prior_content,
                date=get_today_str(),
            )
        else:
            persona_line = next(
                (ln for ln in brief.splitlines() if ln.startswith("PERSONA REQUESTED:")), ""
            )
            persona = persona_line.replace("PERSONA REQUESTED:", "").strip() or "layperson"
            reframe_prompt = _REFRAME_PROMPT.format(
                persona=persona,
                prior_content=prior_content,
                date=get_today_str(),
            )
        model = _get_answer_model()
        response = await ainvoke_with_retry(model, [HumanMessage(content=reframe_prompt)])
        content = str(getattr(response, "content", "") or "").strip()
        if not content:
            content = "I wasn't able to re-present the prior content. Please try again."
        content = _sanitize_response(content)
        await asyncio.to_thread(
            record_transcript, get_session_id(config), "assistant", content, config
        )
        group_end("analyze", "Reformatted prior content" if is_reformat else "Re-framed for persona")
        return {"final_report": content, "messages": [AIMessage(content=content)]}

    retrieval_mode = state.get("retrieval_mode") or resolve_retrieval_mode(
        brief, _latest_user_query(state)
    )

    # Session answer cache — reuse validated answer for near-repeat fee/rate asks.
    from deep_research_from_scratch.numeric_authority import (
        corpus_text_from_sources,
        enforce_numeric_authority,
        get_cached_answer,
        is_rate_or_fee_query,
        store_cached_answer,
    )

    user_query_cache = _latest_user_query(state)
    session_id = get_session_id(config)
    if is_rate_or_fee_query(user_query_cache):
        turn_corpus = corpus_text_from_sources(
            list(state.get("turn_retrieved_sources") or [])
        )
        cached = get_cached_answer(
            session_id, user_query_cache, corpus=turn_corpus
        )
        if cached:
            group_end("analyze", "Cached rate/fee answer")
            group_start("write", "Reusing validated answer", "write")
            content = _sanitize_response(cached)
            record_transcript(session_id, "assistant", content, config)
            group_end("write", "Answer complete (cache)")
            return {
                "final_report": content,
                "messages": [AIMessage(content=content)],
            }

    # MODE 1 — direct LLM answer, no retrieval or source validation
    # Rate/fee queries must not invent figures from training memory.
    if retrieval_mode == 1 and is_rate_or_fee_query(user_query_cache):
        retrieval_mode = 2
    if retrieval_mode == 1:
        group_end("analyze", "Direct answer (no retrieval)")
        group_start("write", "Writing conversational answer", "write")
        emit_think_step("write", "Generating direct answer")
        mode1_prompt = _MODE1_ANSWER_PROMPT.format(
            brief=brief,
            date=get_today_str(),
        )
        try:
            response = await ainvoke_with_retry(
                _get_answer_model_mode1(),
                [HumanMessage(content=mode1_prompt)],
            )
            content = str(getattr(response, "content", "") or "").strip()
        except Exception as exc:  # noqa: BLE001
            logger.warning("generate_normal_answer mode1 failed: %s", exc)
            content = GRACEFUL_ERROR_MESSAGE
        if not content:
            content = "I wasn't able to generate an answer. Please try again."
        user_query = _latest_user_query(state)
        content = await _finalize_normal_answer(
            content,
            query=user_query,
            brief=brief,
            user_query=user_query,
            allow_regenerate=True,
        )
        await asyncio.to_thread(
            record_transcript, get_session_id(config), "assistant", content, config
        )
        group_end("write", "Answer complete")
        return {"final_report": content, "messages": [AIMessage(content=content)]}

    notes = state.get("turn_notes") or ""
    if not notes:
        # Never fall back to session-accumulated notes — that reintroduces
        # prior-topic findings (Court-Fees stickiness) into a fresh turn.
        notes = "No findings."
    findings = notes

    # Trim findings to a reasonable context budget
    char_budget = app_config.NORMAL_FINDINGS_CHAR_BUDGET
    if len(findings) > char_budget:
        findings = findings[:char_budget] + "\n\n[Findings truncated for brevity.]"

    # Deduplicate once more (state reducer may have introduced duplicates) and
    # build the ordered citable list.  This SAME ordering defines [n] numbers —
    # we use it for both the LLM prompt and the appended ### Sources section.
    merged = merge_retrieved_sources(_collect_turn_sources(state), [])
    pre_validation = run_pre_write_validation(
        {**state, "retrieved_sources": assign_source_indices(merged)}
    )
    merged = pre_validation.get("retrieved_sources") or merged
    citable = filter_citable_sources(merged)
    user_query_early = _latest_user_query(state)
    if user_query_early and citable:
        citable = filter_sources_by_citation_domain(user_query_early, citable)

    if not citable:
        from deep_research_from_scratch.numeric_authority import is_rate_or_fee_query

        # For non-rate queries: general snippet rescue from any usable source.
        if not is_rate_or_fee_query(user_query_early or ""):
            relaxed = filter_citable_sources(
                merged, min_trust_score=0, min_relevance_score=0, require_usable=False
            )
            snippet_rescue = [s for s in relaxed if (s.excerpt or "").strip()]
            if user_query_early and snippet_rescue:
                snippet_rescue = filter_sources_by_citation_domain(
                    user_query_early, snippet_rescue
                )
            if snippet_rescue:
                logger.info(
                    "normal answer: snippet-grounded rescue with %d sources",
                    len(snippet_rescue),
                )
                citable = snippet_rescue
        else:
            # Rate/fee rescue: ground ONLY on PRIMARY authoritative-domain sources
            # (eGazette, court sites, indiacode, RBI, Indian Kanoon) even when the
            # page failed to fully fetch this turn (court PDFs / bot walls make
            # fetch flaky, so runs oscillate between "2 fetched → cited" and
            # "1 fetched → citable empty → Schedule not retrieved"). Their snippets
            # are authoritative enough to cite; enforce_numeric_authority still
            # validates every figure against the corpus and tags unsupported ones,
            # so a wrong/absent figure is never stated as fact. General (non-primary)
            # snippets stay excluded for rate/fee — only trusted schedule domains.
            primary_rescue = [
                s
                for s in merged
                if s.authority_tier == "primary" and (s.excerpt or "").strip()
            ]
            if user_query_early and primary_rescue:
                primary_rescue = filter_sources_by_citation_domain(
                    user_query_early, primary_rescue
                )
            if primary_rescue:
                logger.info(
                    "normal answer: rate/fee primary-domain rescue with %d sources",
                    len(primary_rescue),
                )
                citable = primary_rescue

    # Count how many sources have full text fetched (not just snippets)
    fetched_count = sum(1 for s in citable if s.fetched)

    # Hard stop 1 — no sources at all / all searches returned errors.
    all_searches_empty = all(
        "No valid search results" in n or "No sources retrieved" in n or "Search failed" in n
        for n in ([findings] if findings else ["No sources retrieved"])
    )
    if not citable or (fetched_count == 0 and all_searches_empty):
        from deep_research_from_scratch.numeric_authority import is_rate_or_fee_query

        rate_q = is_rate_or_fee_query(_latest_user_query(state) or "")
        # Never Mode-1 invent court fees / RERA rates when retrieval failed.
        if rate_q:
            content = (
                "⚠️ **Schedule not retrieved** — a verified court-fee / stamp / RERA / "
                "regulatory rate schedule could not be fetched for this query.\n\n"
                f"**UNVERIFIED — schedule not retrieved.** Do not rely on any rupee or "
                "percent figure for this question until confirmed against the official "
                "schedule (eGazette / court fee rules / RBI or RERA notification).\n\n"
                "*This is AI-assisted legal research. It does not constitute legal advice.*"
            )
            content = sanitize_output(content)
            await asyncio.to_thread(
                record_transcript, get_session_id(config), "assistant", content, config
            )
            group_end("analyze", "Rate query: schedule not retrieved")
            return {"final_report": content, "messages": [AIMessage(content=content)]}

        if retrieval_mode in (2, 3):
            persona = _persona_from_brief(brief) or _resolve_active_persona(state, _latest_user_query(state))
            try:
                if retrieval_mode == 3:
                    fallback_content = await _regenerate_isolated_answer(
                        _latest_user_query(state),
                        persona,
                        substantive=True,
                        findings=findings if "[Search:" in (findings or "") else "",
                    )
                else:
                    mode1_prompt = _MODE1_ANSWER_PROMPT.format(brief=brief, date=get_today_str())
                    fallback_response = await ainvoke_with_retry(
                        _get_answer_model_mode1(),
                        [HumanMessage(content=mode1_prompt)],
                    )
                    fallback_content = str(getattr(fallback_response, "content", "") or "").strip()
            except Exception as exc:  # noqa: BLE001
                logger.warning("Hard Stop 1 MODE %s fallback failed: %s", retrieval_mode, exc)
                fallback_content = ""
            if fallback_content:
                if retrieval_mode == 3:
                    warning = (
                        "\n\n⚠️ *Live retrieval was unavailable — this answer is based on "
                        "established legal knowledge only and ALL citations in it are "
                        "UNVERIFIED. Do not rely on any specific case citation, section "
                        "number, or figure without confirming it at indiankanoon.org or "
                        "indiacode.nic.in. Consult a qualified Indian lawyer before acting.*"
                    )
                else:
                    warning = (
                        "\n\n⚠️ *Live retrieval was unavailable — answer based on established "
                        "legal knowledge only. Verify independently before relying on any specific "
                        "figures or case citations. For verified sources consult indiankanoon.org "
                        "or a qualified Indian lawyer.*"
                    )
                content = fallback_content + warning
                content = sanitize_output(content)
                await asyncio.to_thread(
                    record_transcript, get_session_id(config), "assistant", content, config
                )
                group_end(
                    "analyze",
                    f"Mode {retrieval_mode} LLM fallback (retrieval unavailable)",
                )
                return {"final_report": content, "messages": [AIMessage(content=content)]}
        content = (
            "⚠️ **Retrieval temporarily unavailable** — verified legal sources could not be "
            "fetched for this query at this time.\n\n"
            "**What to try:**\n"
            "1. Rephrase the query with the Act name and section number for better results.\n"
            "2. Retry — transient network issues sometimes resolve on a second attempt.\n"
            "3. Check indiankanoon.org or indiacode.nic.in directly for authoritative sources.\n\n"
            "*This is AI-assisted legal research. It does not constitute legal advice. Verify citations independently and consult a qualified Indian lawyer before acting on this information.*"
        )
        content = sanitize_output(content)
        await asyncio.to_thread(
            record_transcript, get_session_id(config), "assistant", content, config
        )
        group_end("analyze", "Insufficient sources")
        return {"final_report": content, "messages": [AIMessage(content=content)]}

    # Hard stop 2 — refuse only when there are zero primary-tier sources (fetched OR snippet).
    # Snippet-only primary sources (indiankanoon.org, indiacode.nic.in, etc.) are allowed to
    # proceed; the adequacy_warning below will flag thin retrieval to the writer.
    primary_sources = [
        s for s in citable if s.authority_tier == "primary"
    ]
    if not primary_sources:
        snippet_count = sum(1 for s in citable if not s.fetched)
        content = (
            "⚠️ **Limited sources retrieved** — authoritative primary legal sources "
            "(court judgments, official statute repositories) were not returned for this query.\n\n"
            f"Sources found: {len(citable)} ({fetched_count} fetched, {snippet_count} snippet-only), "
            "but none are from primary authoritative domains.\n\n"
            "**What to try:**\n"
            "1. Rephrase with the Act name and section number (e.g. \"IPC Section 420\").\n"
            "2. Search indiankanoon.org or indiacode.nic.in directly for authoritative sources.\n"
            "3. Retry — transient issues sometimes resolve on a second attempt.\n\n"
            "*This is AI-assisted legal research. It does not constitute legal advice. Verify citations independently and consult a qualified Indian lawyer before acting on this information.*"
        )
        content = sanitize_output(content)
        await asyncio.to_thread(
            record_transcript, get_session_id(config), "assistant", content, config
        )
        group_end("analyze", "Insufficient sources")
        return {"final_report": content, "messages": [AIMessage(content=content)]}

    source_registry = format_writer_source_registry(citable)

    # Build source adequacy warning appended to the prompt when retrieval is thin.
    # This prevents the LLM from filling gaps from training memory.
    adequacy_warning = ""
    min_required = app_config.NORMAL_MIN_FETCHED_SOURCES
    snippet_count = sum(1 for s in citable if not s.fetched and (s.excerpt or "").strip())
    if fetched_count < min_required and snippet_count:
        adequacy_warning = (
            f"\n\nSOURCE ADEQUACY WARNING: Only {fetched_count} of {len(citable)} sources "
            f"have full text fetched (minimum recommended: {min_required}); "
            f"{snippet_count} carry search snippets only. "
            "Claims directly supported by a snippet MAY be made — cite them as "
            "[label] and append '(snippet only — unverified)'. "
            "For claims with NO snippet or fetched support: write explicitly "
            "'NOT FOUND in retrieved sources — independent verification required.' "
            "DO NOT fill any gap from training data memory. "
            "A shorter honest answer is better than a longer hallucinated one."
        )
    elif fetched_count < min_required:
        adequacy_warning = (
            f"\n\nSOURCE ADEQUACY WARNING: Only {fetched_count} of {len(citable)} sources "
            f"have full text fetched (minimum recommended: {min_required}). "
            "For EVERY legal claim where you do not have a fetched source: "
            "write explicitly 'NOT FOUND in retrieved sources — independent verification required.' "
            "DO NOT fill any gap from training data memory. "
            "A shorter honest answer is better than a longer hallucinated one."
        )

    # Inject the topic-specific checklist (Point 8) so the writer verifies
    # topic-critical points the generic prompt cannot anticipate.
    topic_checklist = _get_topic_checklist(brief)
    user_query_for_prompt = _latest_user_query(state)

    if is_draft_request(user_query_for_prompt) or "USER_INTENT: draft" in (brief or "").lower():
        prompt = _DRAFT_ANSWER_PROMPT.format(
            brief=brief,
            findings=findings,
            date=get_today_str(),
        ) + adequacy_warning
        write_label = "Writing draft artifact"
    else:
        prompt = _ANSWER_PROMPT.format(
            brief=brief,
            findings=findings,
            source_registry=source_registry,
            date=get_today_str(),
            topic_checklist=topic_checklist,
        ) + adequacy_warning
        write_label = "Writing legal answer"

    group_end("analyze", "Analysis complete")
    group_start("write", write_label, "write")
    emit_think_step("write", f"Structuring answer with {len(citable)} sources")

    try:
        content_parts: list[str] = []
        async for chunk in astream_with_retry(
            _get_answer_model(retrieval_mode),
            [HumanMessage(content=prompt)],
            config=config,
        ):
            part = str(getattr(chunk, "content", "") or "")
            if part:
                content_parts.append(part)
        content = "".join(content_parts).strip()
    except Exception as exc:  # noqa: BLE001
        logger.warning("generate_normal_answer writer failed: %s", exc)
        content = _RATE_LIMIT_MESSAGE if is_rate_limit_error(exc) else GRACEFUL_ERROR_MESSAGE

    # One continuation attempt if the model hit its token ceiling mid-response.
    # _apply_truncation_guard remains the final safety close if this also truncates.
    user_query = _latest_user_query(state)
    if (
        content
        and content != GRACEFUL_ERROR_MESSAGE
        and _is_truncated(content)
        and should_attempt_continuation(content, user_query)
        and _continuation_is_worthwhile(content)
    ):
        logger.warning("normal answer truncated — attempting one narrow continuation")
        last_fragment = _extract_last_fragment(content)
        continuation_prompt = (
            "You are completing an interrupted legal research response.\n"
            "The response was cut off mid-sentence. Your job is ONLY to:\n"
            "1. Complete the current interrupted sentence or list item\n"
            "2. Close any open formatting (tables, lists, code blocks)\n"
            "3. Add the standard disclaimer if missing\n\n"
            "DO NOT:\n"
            "- Add new sections or topics\n"
            "- Add information not directly continuing from the cut-off point\n"
            "- Generate new legal analysis beyond completing the current thought\n"
            "- Add recommendations, next steps, or related topics\n"
            "- Reference topics from earlier in the conversation\n"
            "- Use 'furthermore', 'additionally', or start new numbered sections\n\n"
            "Maximum 100 words of new content. Stop immediately after the disclaimer.\n\n"
            f'The response ended with:\n"{last_fragment}"\n\n'
            "Complete ONLY from this point. Stop after the disclaimer."
        )
        try:
            cont = await ainvoke_with_retry(
                _get_continuation_model(),
                [HumanMessage(content=continuation_prompt)],
            )
            cont_text = str(getattr(cont, "content", "") or "").strip()
        except Exception as exc:  # noqa: BLE001
            logger.warning("continuation attempt failed: %s", exc)
            cont_text = ""
        if cont_text and _continuation_is_coherent(content, cont_text):
            sep = "" if content.endswith(("\n", " ")) else " "
            content = content + sep + cont_text
        elif _is_truncated(content):
            content = _close_gracefully(content)
    elif content and content != GRACEFUL_ERROR_MESSAGE and _is_truncated(content):
        content = _close_gracefully(content)

    # Guard against hallucinated citation numbers (e.g. [5] when only 3 sources exist)
    content = _validate_inline_citations(content, len(citable))

    # Priority 6 — flag any case names cited that don't appear in retrieved text
    content = _mark_unverified_case_names(content, citable)

    # Improvement 1 — statute section cross-check: verify that every section number
    # appearing in an [India Code:N] sentence is present in the fetched source text.
    content = _verify_statute_sections(content, citable)

    # Improvement 2+3 — fabricated reporter-citation detection and hedging check.
    det = _normal_deterministic_checks(content, findings, citable)
    if not det["passed"]:
        _log_normal_caveats(det)

    persona = _persona_from_brief(brief) or _resolve_active_persona(state, user_query)
    if not validate_response_matches_query(user_query, content):
        regenerated = await _regenerate_isolated_answer(
            user_query,
            persona,
            substantive=bool(findings and findings != "No findings."),
            findings=findings if findings and findings != "No findings." else "",
        )
        if regenerated and validate_response_matches_query(user_query, regenerated):
            content = regenerated
            det = _normal_deterministic_checks(content, findings, citable)
        elif regenerated:
            # Prefer regenerated even if soft check still weak — better than wrong topic
            content = regenerated
            det = _normal_deterministic_checks(content, findings, citable)

    content = strip_fabricated_institutions(content)
    content = ensure_quote_honesty_label(user_query, content)

    # Draft-vs-explain: if user asked for a clause/checklist and we got a memo,
    # regenerate once on the dedicated draft prompt.
    if is_draft_request(user_query) and not validate_draft_deliverable(user_query, content):
        logger.warning("draft deliverable missing — regenerating with draft prompt")
        try:
            draft_prompt = _DRAFT_ANSWER_PROMPT.format(
                brief=brief,
                findings=findings if findings and findings != "No findings." else (
                    "Produce a grounded draft from established Indian commercial practice; "
                    "mark unverified statutory references."
                ),
                date=get_today_str(),
            )
            draft_resp = await ainvoke_with_retry(
                _get_answer_model(2),
                [HumanMessage(content=draft_prompt)],
            )
            drafted = str(getattr(draft_resp, "content", "") or "").strip()
            if drafted and validate_draft_deliverable(user_query, drafted):
                content = drafted
            elif drafted:
                content = drafted
        except Exception as exc:  # noqa: BLE001
            logger.warning("draft regeneration failed: %s", exc)

    # Leading-case post-write: if corpus still lacks the case, disclose; if corpus
    # has it but answer omits it, append retrieval note / fail soft.
    from deep_research_from_scratch.leading_case_validation import (
        append_leading_case_retrieval_note,
        corpus_has_leading_case,
        leading_case_present_ok,
        required_leading_case_names,
    )

    if required_leading_case_names(user_query):
        if not corpus_has_leading_case(user_query, citable):
            content = append_leading_case_retrieval_note(content, user_query)
        elif not leading_case_present_ok(user_query, content, citable):
            content = append_leading_case_retrieval_note(content, user_query)

    content = await _repair_list_if_needed(content)
    content = await _repair_content_gaps_if_needed(content)

    # Cross-turn numeric flip detection (same question, different ₹/%).
    prior_user = ""
    prior_assistant = ""
    humans: list[str] = []
    for msg in state.get("messages") or []:
        role = getattr(msg, "type", None)
        text = str(getattr(msg, "content", "") or "")
        if role == "human" and text.strip():
            humans.append(text.strip())
        elif role == "ai" and text.strip():
            prior_assistant = text
    if len(humans) >= 2:
        prior_user = humans[-2]
    if prior_user and prior_assistant:
        from deep_research_from_scratch.numeric_consistency import (
            annotate_numeric_uncertainty_if_needed,
        )

        content = annotate_numeric_uncertainty_if_needed(
            current_query=user_query,
            prior_query=prior_user,
            prior_assistant=prior_assistant,
            new_answer=content,
        )

    # Strip HTML tags, scraper metadata artifacts, and encoding noise before ToA append.
    content = _sanitize_response(content)

    validation_state = {
        **state,
        "final_report": content,
        "retrieved_sources": citable,
        "source_validations": pre_validation.get("source_validations", []),
    }
    claims, metrics, _verification = run_post_write_validation(validation_state, det)
    content = sanitize_validated_report(content, claims, metrics, None)

    content = _flag_foreign_law(content, citable)

    # Unified citation assembly (guard + domain scrub + ToA + grounding + numeric)
    from deep_research_from_scratch.citation_assembly import assemble_citations

    content = assemble_citations(
        content,
        citable,
        query=user_query,
        brief=brief,
        retrieval_mode=retrieval_mode,
        conversation_id=str(state.get("conversation_id") or get_session_id(config) or ""),
        skip_toa=_has_hard_short_format_override(user_query),
    )

    content = _fix_numbered_list_gaps(content)
    content = _check_numbered_list_content(content)
    content = _apply_truncation_guard(content)
    content = enforce_format_instruction(content, user_query)

    # Cache only when figures are corpus-supported (or already UNVERIFIED).
    corpus = corpus_text_from_sources(citable)
    content, numeric_ok = enforce_numeric_authority(
        content, corpus, query=user_query
    )
    if is_rate_or_fee_query(user_query):
        store_cached_answer(get_session_id(config), user_query, content)

    record_transcript(get_session_id(config), "assistant", content, config)

    group_end("write", "Answer complete")

    return {
        "final_report": content,
        "messages": [AIMessage(content=content)],
        "retrieved_sources": merged,
        "validated_claims": claims,
        "research_metrics": metrics,
    }


# ── Graph construction ──────────────────────────────────────────────────────────


def _route_after_brief(state: AgentState) -> str:
    """Skip search for persona-switch/reformat re-presentations and MODE 1 (no retrieval)."""
    brief = state.get("research_brief", "")
    if "TURN_TYPE: PERSONA_SWITCH" in brief or "TURN_TYPE: REFORMAT" in brief:
        return "generate_normal_answer"
    mode = state.get("retrieval_mode") or resolve_retrieval_mode(
        brief, _latest_user_query(state)
    )
    if mode == 1:
        return "generate_normal_answer"
    return "normal_researcher"


normal_researcher_builder = StateGraph(AgentState, input_schema=AgentInputState)

normal_researcher_builder.add_node("load_memory", load_memory)
normal_researcher_builder.add_node("compact_conversation", compact_conversation)
normal_researcher_builder.add_node("reset_turn_context", reset_turn_context)
normal_researcher_builder.add_node("clarify_with_user", clarify_with_user)
normal_researcher_builder.add_node("resolve_entities", resolve_entities_node)
normal_researcher_builder.add_node("write_research_brief", write_normal_research_brief)
normal_researcher_builder.add_node("normal_researcher", normal_researcher)
normal_researcher_builder.add_node("generate_normal_answer", generate_normal_answer)

normal_researcher_builder.add_edge(START, "reset_turn_context")
normal_researcher_builder.add_edge("reset_turn_context", "load_memory")
normal_researcher_builder.add_edge("load_memory", "compact_conversation")
normal_researcher_builder.add_edge("compact_conversation", "clarify_with_user")
normal_researcher_builder.add_edge("resolve_entities", "write_research_brief")
normal_researcher_builder.add_conditional_edges(
    "write_research_brief",
    _route_after_brief,
    {"normal_researcher": "normal_researcher", "generate_normal_answer": "generate_normal_answer"},
)
normal_researcher_builder.add_edge("normal_researcher", "generate_normal_answer")
normal_researcher_builder.add_edge("generate_normal_answer", END)
