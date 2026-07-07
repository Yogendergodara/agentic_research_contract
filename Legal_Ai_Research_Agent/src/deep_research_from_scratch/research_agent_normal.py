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

from deep_research_from_scratch.config import config as app_config
from deep_research_from_scratch.domain_policy import (
    official_fallback_site_queries,
    primary_trusted_site_queries,
)
from deep_research_from_scratch.model_config import (
    ainvoke_with_retry,
    astream_with_retry,
    get_chat_model,
    invoke_with_retry,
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
    FORMAT_SELF_CHECK_BLOCK,
    RESPONSE_FORMAT_PROMPT_BLOCK,
    TOA_SOURCE_ISOLATION_BLOCK,
    transform_messages_into_normal_research_topic_prompt,
)
from deep_research_from_scratch.report_sources import (
    cited_source_indices,
    is_universal_toa_exclusion,
)
from deep_research_from_scratch.state_scope import AgentInputState, AgentState, ResearchQuestion
from deep_research_from_scratch.mcp_client import get_retrieval_client
from deep_research_from_scratch.retrieval_bridge import (
    format_fetch_result,
    format_retrieval_results,
)
from deep_research_from_scratch.report_sources import linkify_citations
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
from deep_research_from_scratch.retrieval_mode import resolve_retrieval_mode
from deep_research_from_scratch.utils import get_today_str

logger = logging.getLogger(__name__)

# ── LLM instances ──────────────────────────────────────────────────────────────

_answer_model = None
_brief_model = None
_search_model = None


_answer_model_mode1 = None


def _get_answer_model():
    global _answer_model
    if _answer_model is None:
        _answer_model = get_chat_model("writer", max_tokens=app_config.NORMAL_ANSWER_MAX_TOKENS)
    return _answer_model


def _get_answer_model_mode1():
    global _answer_model_mode1
    if _answer_model_mode1 is None:
        _answer_model_mode1 = get_chat_model(
            "fast",
            max_tokens=app_config.NORMAL_MODE1_ANSWER_MAX_TOKENS,
        )
    return _answer_model_mode1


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
4. (Optional) Broader fallback if fewer than {max_queries} distinct angles exist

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

══════════════════════════════════════════
3. OUTPUT FORMAT — MODE 3 ONLY (full structured answer)
══════════════════════════════════════════
Use this structure ONLY when RETRIEVAL_MODE is 3 (or complex legal analysis with retrieved sources).
For MODE 1 or MODE 2, follow the RESPONSE FORMAT block above — do NOT use this template.

# [Short title]

## Direct Answer

**[ESTABLISHED/LIKELY/UNCERTAIN/NOT FOUND]** [Open with a one-sentence direct conclusion (Yes / No / Likely yes / Likely no). Then a substantive paragraph of 150–200 words covering: (a) the governing rule and its statutory basis, (b) the key conditions, exceptions, or permitted cases, (c) the practical consequence for the user's situation, and (d) the leading authority supporting it — all with inline [Label:n] citations. This section must stand alone: a reader who stops here should know the answer, why, and what it means for them.]

## Key Authorities

Compact list (max 5) — only sources cited in the body.

## Analysis

[1–2 short paragraphs — only if analysis adds beyond Direct Answer.]

## Next Steps

[Only for action-oriented queries — 2–3 numbered steps.]

## Scope & Currency

**Jurisdiction:** [India + state HC if known]
**Applicable law:** [Statute + section, if known]
**Date sensitivity:** [Code regime or N/A]

*This is AI-assisted legal research. It does not constitute legal advice. Verify citations independently and consult a qualified Indian lawyer before acting on this information.*

The answer ALWAYS comes first: never place Jurisdiction/Applicable law/Date sensitivity above the Direct Answer — they belong only in `## Scope & Currency` at the end.

══════════════════════════════════════════
4. DO NOT INCLUDE (unless MODE 3 warrants it)
══════════════════════════════════════════
- Topic Snapshot, Key Points, Suggested Follow-up Queries for MODE 1 and MODE 2
- At a Glance tables, Case Timeline, or Table of Authorities (system may append sources separately)
- Platform names as legal authorities in running prose
- HTML tags or scraper artifacts in output

"""
    + TOA_SOURCE_ISOLATION_BLOCK
    + """
══════════════════════════════════════════
5. TRUNCATION PREVENTION & SELF-CHECK
══════════════════════════════════════════
"""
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
"""
)

_MODE1_ANSWER_PROMPT = """\
You are Nyaya AI, an Indian legal research assistant. You are not a lawyer and do not give legal advice.

RETRIEVAL_MODE: 1 — No web retrieval was performed. Answer from well-established Indian legal knowledge.

Research brief:
{brief}

Date: {date}

Answer in plain prose only:
- 2–5 sentences for simple definitions; 1–3 short paragraphs for conceptual explanations
- Maximum 200 words unless the concept genuinely requires more
- NO headers (no ##), NO bullet lists unless naturally needed (e.g. five elements)
- NO Topic Snapshot, Key Authorities, Key Points, Analysis, Table of Authorities
- NO "Jurisdiction:", "Applicable law:", or "Date sensitivity:" headers
- For criminal sections, note BNS transition where relevant (e.g. IPC 306 → BNS 108 from 1 July 2024)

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
}

_TOPIC_KEYWORDS: dict[str, list[str]] = {
    "bail": ["bail", "anticipatory bail", "custody", "remand", "detention",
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
    """Strip HTML tags, scraper metadata, and encoding artifacts from AI output."""
    return sanitize_output(content)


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


def _append_sources_section(report: str, sources: list[RetrievedSource]) -> str:
    """Append a ## Table of Authorities section matching the new output template.

    Sources are grouped by type (Statutes → Case Law → Web) and labelled using
    the same [Label:n] tokens emitted by format_writer_source_registry, so every
    inline citation in the answer maps directly to a row in this table.
    [fetched] = full text was retrieved; [snippet only] = only a search excerpt.

    Only sources cited in the answer body are included; universal exclusions
    (Wikipedia, contact pages, US law sites, etc.) are omitted. If no cited
    sources remain, the ToA section is omitted entirely.
    """
    if not sources:
        return report

    cited = _cited_source_indices(report)
    if not cited:
        return report

    eligible: list[tuple[int, RetrievedSource]] = []
    for index, src in enumerate(sources, 1):
        if index not in cited:
            continue
        if _is_universal_toa_exclusion(src):
            continue
        url = (src.url or "").strip()
        if not url.startswith("http"):
            continue
        eligible.append((index, src))

    if not eligible:
        return report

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
    """Insert placeholder lines where numbered list items are skipped.

    Operates line-by-line so the placeholder appears at the gap site rather than
    appended at the end of the response. Resets tracking on blank lines (new list).
    """
    lines = text.split("\n")
    result: list[str] = []
    prev_num: int | None = None

    for line in lines:
        m = re.match(r"^(\s*)(\d+)\.\s+\S", line)
        if m:
            num = int(m.group(2))
            indent = m.group(1)
            if prev_num is not None and num > prev_num + 1 and num != 1:
                for missing in range(prev_num + 1, num):
                    # Same text _check_numbered_list_content() emits, so the inserted
                    # line survives that pass unchanged.
                    result.append(
                        f"{indent}{missing}. "
                        "[Analysis of this point continues — query for more detail]"
                    )
                    logger.warning(
                        "_fix_numbered_list_gaps: inserted placeholder for missing step %d", missing
                    )
            prev_num = num
        elif not line.strip():
            prev_num = None
        result.append(line)

    return "\n".join(result)


_ITEM_PLACEHOLDER_PATTERNS = (
    "step details not generated",
    "please ask again",
    "details not available",
    "not generated",
    "content not generated",
)


def _check_numbered_list_content(text: str) -> str:
    """Replace empty or placeholder-content numbered items with a cleaner message."""
    lines = text.split("\n")
    result: list[str] = []
    for line in lines:
        m = re.match(r"^(\s*)(\d+)\.\s*(.*)", line)
        if m:
            indent, num, content = m.group(1), m.group(2), m.group(3)
            content_stripped = content.strip()
            is_empty_or_placeholder = not content_stripped or any(
                p in content_stripped.lower() for p in _ITEM_PLACEHOLDER_PATTERNS
            )
            if is_empty_or_placeholder:
                result.append(
                    f"{indent}{num}. [Analysis of this point continues — query for more detail]"
                )
                logger.warning(
                    "_check_numbered_list_content: empty/placeholder item at %s", num
                )
            else:
                result.append(line)
        else:
            result.append(line)
    return "\n".join(result)


def _apply_truncation_guard(text: str) -> str:
    """Append truncation notice and enforce disclaimer before user delivery.

    Checks:
    1. Mid-sentence truncation — last prose char is not sentence-ending punctuation.
    2. Numbered list gap — e.g. items 1, 2, 4 with 3 missing.
    3. Disclaimer presence — appends standard disclaimer if absent.
    """
    if not text:
        return text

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
# Rather than silently masking problems, we append a visible block so the reader
# knows exactly what was flagged and must be independently verified — the same
# "fail-open but transparent" principle used in the full deep-research pipeline.


def _append_normal_caveats(content: str, det: dict) -> str:
    """Append a structured verification-notes block when deterministic checks flag issues."""
    parts: list[str] = []
    if det.get("fabricated"):
        cites = "; ".join(det["fabricated"])
        parts.append(
            "**Unverified reporter citations** (present in answer but absent from all "
            f"retrieved sources — may be hallucinated): {cites}"
        )
    if det.get("hedged_despite_sources"):
        count = det.get("fetched_count", 0)
        parts.append(
            f"**Confidence gap**: uncertainty language used despite {count} fetched "
            "primary source(s). Review the cited sources directly to form a definitive "
            "conclusion rather than relying on the hedged language above."
        )
    if not parts:
        return content
    lines = ["---", "", "**Answer Verification Notes**", ""]
    lines += [f"> - {p}" for p in parts]
    return content + "\n\n" + "\n".join(lines)


# ── Node: write_normal_research_brief — concise brief for quick answers ────────


def write_normal_research_brief(state: AgentState, config: RunnableConfig) -> dict:
    """Transform the user query into a short research brief (not a full memo plan)."""
    structured_output_model = _get_brief_model().with_structured_output(ResearchQuestion)

    latest_user_text = ""
    for msg in reversed(state.get("messages", [])):
        if isinstance(msg, HumanMessage) and isinstance(msg.content, str):
            latest_user_text = msg.content
            break

    # Scope group is opened in load_memory; continue it instead of re-opening
    # (which resets the UI timer and keeps "Understanding your query" visible).
    emit_think_step("scope", "Reviewing conversation context")

    try:
        response = invoke_with_retry(
            structured_output_model,
            [
                HumanMessage(
                    content=transform_messages_into_normal_research_topic_prompt.format(
                        messages=get_buffer_string(state.get("messages", [])),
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
    retrieval_mode = resolve_retrieval_mode(brief_text, latest_user_text)

    return {
        "research_brief": brief_text,
        "retrieval_mode": retrieval_mode,
        "supervisor_messages": [HumanMessage(content=f"{brief_text}.")],
        "turn_retrieved_sources": [],
        "turn_notes": "",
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
    if not queries:
        queries = [brief[:300] or _latest_user_query(state)[:300] or "site:indiankanoon.org India law"]

    emit_think_step("search_web", "Planning search queries")

    # 2. Execute searches and fetch top results asynchronously
    client = get_retrieval_client()
    all_snippets: list[str] = []
    sources: list[RetrievedSource] = []
    fetched_urls: set[str] = set()
    fetch_count = 0

    def _fetch_rank(src: RetrievedSource) -> tuple:
        url_lower = (src.url or "").lower()
        is_search = 1 if _is_search_page(src.url) else 0
        is_sc = 0 if any(d in url_lower for d in (
            "digiscr.sci.gov.in", "main.sci.gov.in", "sci.gov.in"
        )) else 1
        tier_rank = {"primary": 0, "secondary": 1, "unknown": 2}.get(
            src.authority_tier, 2
        )
        return (is_search, is_sc, tier_rank)

    def _select_fetch_candidates(
        candidates: list[RetrievedSource], *, limit: int
    ) -> list[RetrievedSource]:
        """Reserve the top-ranked unfetched URLs against the global fetch budget."""
        nonlocal fetch_count
        selected: list[RetrievedSource] = []
        for src in sorted(candidates, key=_fetch_rank)[:limit]:
            if fetch_count >= max_fetches:
                break
            url = src.url or ""
            if not url or url in fetched_urls:
                continue
            fetched_urls.add(url)
            fetch_count += 1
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
        full_text = format_fetch_result(data, url)
        snippet = f"[Fetched: {url}]\n{full_text[:3000]}" if full_text else None
        fetched_src = source_from_fetch(url, data, app_config.FETCH_MAX_CHARS)
        if fetched_src is not None:
            fetched_src.fetched = True
        return snippet, fetched_src

    async def _fetch_batch(selected: list[RetrievedSource]) -> None:
        """Fetch the selected URLs concurrently, appending results in order."""
        if not selected:
            return
        for snippet, fetched_src in await asyncio.gather(
            *(_fetch_one(src) for src in selected)
        ):
            if snippet:
                all_snippets.append(snippet)
            if fetched_src is not None:
                sources.append(fetched_src)

    async def _run_search(query: str) -> tuple[str, list[Any], str | None]:
        emit_search_status(query)
        try:
            hits = await client.search(
                query=query,
                search_type="all",
                max_results=results_per_query,
                tenant_id=tenant_id,
            )
            return query, hits, None
        except Exception as exc:  # noqa: BLE001
            logger.warning("normal_researcher search failed query=%r: %s", query[:120], exc)
            return query, [], str(exc)

    search_outcomes = await asyncio.gather(*[_run_search(q) for q in queries])

    fetch_selected: list[RetrievedSource] = []
    for query, hits, search_error in search_outcomes:
        if search_error:
            all_snippets.append(f"[Search: {query}]\nSearch failed: {search_error}")

        snippet_text = format_retrieval_results(hits)
        if snippet_text:
            all_snippets.append(f"[Search: {query}]\n{snippet_text}")

        new_sources = sources_from_search_hits(hits)
        sources.extend(new_sources)
        fetch_selected.extend(_select_fetch_candidates(new_sources, limit=2))

    # One concurrent fetch wave for all queries' picks — fetching one URL at a
    # time was the dominant retrieval cost (up to max_fetches × 5-20s serial).
    await _fetch_batch(fetch_selected)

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
    }


# ── Node: generate_normal_answer ───────────────────────────────────────────────


async def generate_normal_answer(state: AgentState, config: RunnableConfig) -> dict:
    """Draft a concise answer from normal research findings."""
    group_start("analyze", "Analyzing findings", "analyze")
    emit_think_step("analyze", "Reviewing retrieved sources")

    brief = state.get("research_brief") or ""

    # PERSONA_SWITCH bypass — re-frame existing conversation content, skip source pipeline
    if "TURN_TYPE: PERSONA_SWITCH" in brief:
        persona_line = next(
            (ln for ln in brief.splitlines() if ln.startswith("PERSONA REQUESTED:")), ""
        )
        persona = persona_line.replace("PERSONA REQUESTED:", "").strip() or "layperson"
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

        reframe_prompt = _REFRAME_PROMPT.format(
            persona=persona,
            prior_content=last_ai_content or prior_summary or "No prior content available.",
            date=get_today_str(),
        )
        model = _get_answer_model()
        response = await ainvoke_with_retry(model, [HumanMessage(content=reframe_prompt)])
        content = str(getattr(response, "content", "") or "").strip()
        if not content:
            content = "I wasn't able to re-frame the prior content. Please try again."
        content = _sanitize_response(content)
        await asyncio.to_thread(
            record_transcript, get_session_id(config), "assistant", content, config
        )
        group_end("analyze", "Re-framed for persona")
        return {"final_report": content, "messages": [AIMessage(content=content)]}

    retrieval_mode = state.get("retrieval_mode") or resolve_retrieval_mode(
        brief, _latest_user_query(state)
    )

    # MODE 1 — direct LLM answer, no retrieval or source validation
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
        content = _sanitize_response(content)
        await asyncio.to_thread(
            record_transcript, get_session_id(config), "assistant", content, config
        )
        group_end("write", "Answer complete")
        return {"final_report": content, "messages": [AIMessage(content=content)]}

    notes = state.get("turn_notes") or ""
    if not notes:
        note_list = state.get("notes") or []
        notes = "\n\n".join(note_list) if note_list else "No findings."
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

    # Count how many sources have full text fetched (not just snippets)
    fetched_count = sum(1 for s in citable if s.fetched)

    # Hard stop 1 — no sources at all / all searches returned errors.
    all_searches_empty = all(
        "No valid search results" in n or "No sources retrieved" in n or "Search failed" in n
        for n in ([findings] if findings else ["No sources retrieved"])
    )
    if not citable or (fetched_count == 0 and all_searches_empty):
        # TIER 3 fallback: answer from LLM knowledge with a mode-specific warning.
        # MODE 1 never reaches this point — it returns early above.
        # MODE 2: targeted retrieval failed → live-retrieval warning.
        # MODE 3: full pipeline failed → stronger citations-unverified warning.
        if retrieval_mode in (2, 3):
            try:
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
    if fetched_count < min_required:
        adequacy_warning = (
            f"\n\nSOURCE ADEQUACY WARNING: Only {fetched_count} of {len(citable)} sources "
            f"have full text fetched (minimum recommended: {min_required}). "
            "The remaining sources are search-snippet only. "
            "For EVERY legal claim where you do not have a fetched source: "
            "write explicitly 'NOT FOUND in retrieved sources — independent verification required.' "
            "DO NOT fill any gap from training data memory. "
            "A shorter honest answer is better than a longer hallucinated one."
        )

    # Inject the topic-specific checklist (Point 8) so the writer verifies
    # topic-critical points the generic prompt cannot anticipate.
    topic_checklist = _get_topic_checklist(brief)

    prompt = _ANSWER_PROMPT.format(
        brief=brief,
        findings=findings,
        source_registry=source_registry,
        date=get_today_str(),
        topic_checklist=topic_checklist,
    ) + adequacy_warning

    group_end("analyze", "Analysis complete")
    group_start("write", "Writing legal answer", "write")
    emit_think_step("write", f"Structuring answer with {len(citable)} sources")

    try:
        content_parts: list[str] = []
        async for chunk in astream_with_retry(
            _get_answer_model(),
            [HumanMessage(content=prompt)],
            config=config,
        ):
            part = str(getattr(chunk, "content", "") or "")
            if part:
                content_parts.append(part)
        content = "".join(content_parts).strip()
    except Exception as exc:  # noqa: BLE001
        logger.warning("generate_normal_answer writer failed: %s", exc)
        content = GRACEFUL_ERROR_MESSAGE

    # Guard against hallucinated citation numbers (e.g. [5] when only 3 sources exist)
    content = _validate_inline_citations(content, len(citable))

    # Priority 6 — flag any case names cited that don't appear in retrieved text
    content = _mark_unverified_case_names(content, citable)

    # Improvement 1 — statute section cross-check: verify that every section number
    # appearing in an [India Code:N] sentence is present in the fetched source text.
    content = _verify_statute_sections(content, citable)

    # Point 7 — foreign law guard: flag references to foreign courts not backed by
    # an Indian authority that explicitly adopted the foreign principle.
    content = _flag_foreign_law(content, citable)

    # Improvement 2+3 — fabricated reporter-citation detection and hedging check.
    # Both are deterministic (no extra API call) and run on the already-generated text.
    det = _normal_deterministic_checks(content, findings, citable)
    if not det["passed"]:
        content = _append_normal_caveats(content, det)

    # Strip HTML tags, scraper metadata artifacts, and encoding noise before ToA append.
    content = _sanitize_response(content)

    # Append a structured ### Sources section using the same [n] numbering as the
    # registry the LLM was given — so inline refs and footer entries always align.
    content = _append_sources_section(content, citable)
    content = linkify_citations(content, citable)

    # Lightweight post-write validation (claim + citation checks)
    validation_state = {
        **state,
        "final_report": content,
        "retrieved_sources": citable,
        "source_validations": pre_validation.get("source_validations", []),
    }
    claims, metrics, _verification = run_post_write_validation(validation_state, det)
    content = sanitize_validated_report(content, claims, metrics, None)

    content = sanitize_output(content)
    content = _fix_numbered_list_gaps(content)
    content = _check_numbered_list_content(content)
    content = _apply_truncation_guard(content)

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
    """Skip search for persona-switch re-frames and MODE 1 (no retrieval)."""
    brief = state.get("research_brief", "")
    if "TURN_TYPE: PERSONA_SWITCH" in brief:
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

normal_researcher_builder.add_edge(START, "load_memory")
normal_researcher_builder.add_edge("load_memory", "compact_conversation")
normal_researcher_builder.add_edge("compact_conversation", "reset_turn_context")
normal_researcher_builder.add_edge("reset_turn_context", "clarify_with_user")
normal_researcher_builder.add_edge("resolve_entities", "write_research_brief")
normal_researcher_builder.add_conditional_edges(
    "write_research_brief",
    _route_after_brief,
    {"normal_researcher": "normal_researcher", "generate_normal_answer": "generate_normal_answer"},
)
normal_researcher_builder.add_edge("normal_researcher", "generate_normal_answer")
normal_researcher_builder.add_edge("generate_normal_answer", END)
