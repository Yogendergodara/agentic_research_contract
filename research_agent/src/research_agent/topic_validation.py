"""Hard gates for self-contained new-topic detection and response-topic validation."""

from __future__ import annotations

import logging
import re

logger = logging.getLogger(__name__)

_SELF_CONTAINED_RE = re.compile(
    r"^\s*(?:what is|what are|define|explain|tell me about|quote)\s+"
    r"(?:a\s+|an\s+|the\s+)?(.+?)\s*\??\s*$",
    re.IGNORECASE,
)

_CORE_SUBJECT_RE = re.compile(
    r"(?:what is|define|explain|quote)\s+(?:a\s+|an\s+|the\s+)?"
    r"([a-zA-Z][a-zA-Z0-9\s\(\)\-]{2,80}?)(?:\?|$|\.)",
    re.IGNORECASE,
)

_SECTION_ACT_RE = re.compile(
    r"\bsection\s+(\d+[A-Za-z]*(?:\s*\([^)]+\))?)\b.*?\b(?:of\s+(?:the\s+)?)?"
    r"([A-Za-z][A-Za-z0-9\s,&\-]{2,60}?(?:Act|Code|Sanhita|Adhiniyam|Rules?))\b"
    r"|"
    r"\b([A-Za-z][A-Za-z0-9\s,&\-]{2,60}?(?:Act|Code|Sanhita|Adhiniyam))\b.*?"
    r"\bsection\s+(\d+[A-Za-z]*(?:\s*\([^)]+\))?)\b",
    re.IGNORECASE | re.DOTALL,
)

# Soft pronouns that only count as continuation when the query is short or
# lacks its own legal subject (see is_strong_follow_up).
_CONTINUATION_SIGNALS = re.compile(
    r"\b(that|this|it|those|these|same|above|earlier|previous|given that|"
    r"following|continue|elaborate|does that|would that|more detail|"
    r"tell me more|go deeper|expand on)\b",
    re.IGNORECASE,
)

# Document deixis when a session already holds uploaded contract text.
# Keep aligned with legal_ai_platform.session.v1_contract_reuse (explicit typos only).
_DOC_DET = r"(?:this|the|his|her|that|our|my|said|hihs|hsi|ths|htis)"
_DOC_NOUN = (
    r"(?:contract|conrtact|contrcat|contrat|agreements?|agrement|agreemnt|"
    r"nda|msa|sow|document|pdf|file|attachment)"
)
_DOC_DEICTIC_FOLLOWUP_RE = re.compile(
    rf"\b("
    rf"{_DOC_DET}\s+{_DOC_NOUN}|"
    rf"under\s+{_DOC_DET}\s+(?:agreement|contract|nda|conrtact)|"
    rf"in\s+{_DOC_DET}\s+(?:agreement|contract|nda|conrtact)|"
    rf"attached|uploaded|"
    rf"explain\s+(?:me\s+)?(?:about\s+)?{_DOC_DET}\s+{_DOC_NOUN}|"
    rf"explain\s+{_DOC_NOUN}"
    rf")\b",
    re.IGNORECASE,
)


def is_document_deictic_followup(query: str) -> bool:
    """True when the query refers to a previously uploaded agreement/document."""
    return bool(_DOC_DEICTIC_FOLLOWUP_RE.search(query or ""))

# "what about X" often introduces a NEW subject; treat as weak unless short.
_WEAK_WHAT_ABOUT_RE = re.compile(r"\bwhat about\b", re.IGNORECASE)

_STRONG_FOLLOW_UP_RE = re.compile(
    r"^\s*(?:"
    r"yes(?:\s+please)?|yep|yeah|sure|ok|okay|please|go (?:on|ahead)|continue|"
    r"tell me more|elaborate|more detail|in detail|expand(?:\s+on\s+that)?|"
    r"explain (?:that|this|more)|same (?:topic|question)|"
    r"and\?|then\?|so\?|what else\?|what next\?|"
    # Direction picker / proceed after suggest_directions
    r"(?:option|angle|choice|number)\s*[#:]?\s*[1-4]|"
    r"[1-4](?:\s*[\.\)\:])?|"
    r"go\s+with\s+(?:the\s+)?(?:first|second|third|fourth|option\s*[1-4]|angle\s*[1-4])|"
    r"(?:do|start|begin|run)\s+(?:the\s+)?research|"
    r"research\s+(?:this|that|it|now)|"
    r"no\s+next\s+question|"
    r"proceed(?:\s+with\s+research)?"
    r")\s*[.!]?\s*$",
    re.IGNORECASE,
)

# Bare "1" / "2." / "option 3" selections from the direction picker.
_DIRECTION_SELECT_RE = re.compile(
    r"^\s*(?:(?:option|angle|choice|number)\s*[#:]?\s*)?([1-4])(?:\s*[\.\)\:])?\s*$",
    re.IGNORECASE,
)

_TOPIC_CHANGE_RE = re.compile(
    r"(?:"
    r"different\s+legal\s+matter|"
    r"different\s+(?:topic|question|issue|matter)|"
    r"new\s+(?:legal\s+)?(?:topic|question|matter|issue)|"
    r"something\s+else|"
    r"another\s+(?:topic|question|matter)|"
    r"change\s+(?:the\s+)?(?:topic|subject)|"
    r"unrelated\s+(?:question|topic)|"
    r"start\s+over|"
    r"fresh\s+(?:start|question)|"
    r"let'?s\s+talk\s+about\s+something\s+else|"
    r"switching\s+(?:topics?|subjects?)"
    r")",
    re.IGNORECASE,
)

_NAMED_CODES: dict[str, tuple[str, ...]] = {
    "bns": ("bns", "bharatiya nyaya sanhita"),
    "bnss": ("bnss", "bharatiya nagarik suraksha sanhita"),
    "bsa": ("bsa", "bharatiya sakshya adhiniyam"),
    "dpdp": ("dpdp", "digital personal data protection"),
    "ibc": ("ibc", "insolvency and bankruptcy"),
    "ni act": ("negotiable instruments", "ni act", "section 138"),
    "companies act": ("companies act", "section 185", "section 169"),
    "arbitration": ("arbitration", "section 34", "patent illegality"),
}

_NAMED_CODE_QUERY_RE = re.compile(
    r"\b("
    r"bns|bnss|bsa|dpdp|"
    r"bharatiya\s+nyaya\s+sanhita|"
    r"bharatiya\s+nagarik\s+suraksha\s+sanhita|"
    r"bharatiya\s+sakshya\s+adhiniyam|"
    r"digital\s+personal\s+data\s+protection|"
    r"insolvency\s+and\s+bankruptcy\s+code|ibc|"
    r"negotiable\s+instruments\s+act|"
    r"companies\s+act|"
    r"arbitration\s+(?:and\s+conciliation\s+)?act"
    r")\b",
    re.IGNORECASE,
)

# Predecessor codes that must not silently replace an explicitly named new code.
_PREDECESSOR_WHEN_NAMED = {
    "bns": ("ipc", "indian penal code"),
    "bnss": ("crpc", "cr.p.c", "code of criminal procedure"),
    "bsa": ("indian evidence act", "evidence act"),
}

_FABRICATED_INSTITUTIONS = (
    "kadapa committee",
    "kadapa board",
)

_WRONG_TOPIC_MARKERS: dict[str, tuple[str, ...]] = {
    "companies act": ("arbitration", "patent illegality", "section 34(2a)", "section 34(2)"),
    "loans to directors": ("arbitration", "patent illegality"),
    "section 185": ("arbitration", "patent illegality", "34(2a)"),
    "section 169": ("patent illegality", "arbitration", "34(2a)"),
    "security deposit": ("patent illegality", "arbitration", "kadapa", "dpdp"),
    "landlord": ("patent illegality", "arbitration", "kadapa"),
    "tenant": ("patent illegality", "arbitration"),
    "maternity": ("patent illegality", "arbitration", "34(2a)", "section 34", "498a", "498-a"),
    "esop": ("patent illegality", "arbitration", "34(2a)", "section 34"),
    "share purchase": ("patent illegality", "arbitration", "34(2a)"),
    "change of control": ("patent illegality", "arbitration", "34(2a)"),
    "unvested": ("patent illegality", "arbitration", "34(2a)"),
    "terminated": ("patent illegality", "34(2a)"),
    "employee": ("patent illegality", "34(2a)"),
    "whistleblower": ("patent illegality", "34(2a)"),
    "llp": ("employees automatically become partners",),
    "live-in": ("danial latifi",),
    "live in": ("danial latifi",),
    "saas": ("moneywise", "muthoot", "cbi.gov.in"),
    "liability cap": ("moneywise", "muthoot"),
    "grandparent": ("moneywise", "muthoot"),
    "visitation": ("moneywise", "muthoot"),
    "nclt": ("cbi.gov.in", "nia.gov.in"),
    "adjournment": ("court-fees", "court fees", "delhi court fee", "court fee amendment"),
    "video conferenc": ("court-fees", "court fees", "delhi court fee", "court fee amendment"),
    "video-conferenc": ("court-fees", "court fees", "delhi court fee"),
    "guarantee": ("court-fees", "court fees", "delhi court fee", "court fee amendment"),
    "guarantor": ("court-fees", "court fees", "delhi court fee"),
    "employment termination": ("court-fees", "court fees", "delhi court fee"),
    "foreign law firm": ("court-fees", "court fees", "delhi court fee"),
}


_TOPIC_TOKEN_STOP = frozenset(
    {
        "the", "and", "for", "with", "from", "that", "this", "what", "when", "will",
        "our", "are", "is", "to", "of", "a", "an", "in", "on", "at", "by", "or",
        "we", "can", "has", "have", "was", "be", "as", "if", "not", "about",
        "under", "india", "indian", "law", "legal", "please", "tell", "me",
    }
)


def _content_tokens(text: str) -> set[str]:
    """Extract content tokens including digit-leading section numbers (169, 34)."""
    return {
        t.lower()
        for t in re.findall(r"[A-Za-z][A-Za-z0-9\-]{2,}|\d{1,5}[A-Za-z]?", text or "")
        if t.lower() not in _TOPIC_TOKEN_STOP
    }


def topics_are_disjoint(current: str, prior: str, *, threshold: float = 0.12) -> bool:
    """True when current and prior topics share near-zero content-token Jaccard overlap."""
    a = _content_tokens(current)
    b = _content_tokens(prior)
    if not a or not b:
        return False
    overlap = len(a & b) / max(1, len(a | b))
    return overlap < threshold


def has_continuation_signals(query: str) -> bool:
    """True when the query contains soft referential language.

    Prefer ``is_strong_follow_up`` for isolation decisions — bare pronouns in a
    long self-contained question must not suppress isolation.
    """
    return bool(_CONTINUATION_SIGNALS.search(query or ""))


def is_direction_selection(query: str) -> bool:
    """True when the user is picking a numbered research angle (1–4)."""
    return bool(_DIRECTION_SELECT_RE.match((query or "").strip()))


def parse_direction_selection_index(query: str) -> int | None:
    """Return 0-based direction index when query is a picker selection, else None."""
    match = _DIRECTION_SELECT_RE.match((query or "").strip())
    if not match:
        return None
    try:
        n = int(match.group(1))
    except (TypeError, ValueError):
        return None
    if 1 <= n <= 4:
        return n - 1
    return None


def is_strong_follow_up(query: str) -> bool:
    """True only when the query is clearly continuing the prior exchange.

    Short affirmatives / expand-requests count. Long questions with their own
    statute/section subject do NOT — even if they contain 'this'/'that'/'what about'.
    """
    text = (query or "").strip()
    if not text:
        return False
    if is_direction_selection(text):
        return True
    if _STRONG_FOLLOW_UP_RE.match(text):
        return True
    word_count = len(text.split())
    # "do research" / "start research now" after direction picker
    if word_count <= 12 and re.search(
        r"\b(?:do|start|begin|run)\s+(?:the\s+)?research\b|"
        r"\bresearch\s+(?:this|that|it|now)\b|"
        r"\bno\s+next\s+question\b",
        text,
        re.IGNORECASE,
    ):
        return True
    # Short pronoun-heavy follow-ups ("what about that?", "and this clause?")
    if word_count <= 8 and _CONTINUATION_SIGNALS.search(text):
        if not _SECTION_ACT_RE.search(text) and not _NAMED_CODE_QUERY_RE.search(text):
            return True
    # "what about X" with a new named subject is a topic switch, not a follow-up
    if _WEAK_WHAT_ABOUT_RE.search(text):
        if word_count >= 6 and (
            _SECTION_ACT_RE.search(text) or _NAMED_CODE_QUERY_RE.search(text)
        ):
            return False
        if word_count <= 6:
            return True
    return False


def is_default_isolate_query(query: str) -> bool:
    """Prefer isolation over bleed for non-follow-up legal questions.

    If the query lacks a strong follow-up signal and has at least one content token,
    treat it as a fresh topic unless an upstream FOLLOW_UP classification applies.
    """
    text = (query or "").strip()
    if not text:
        return False
    if is_strong_follow_up(text):
        return False
    return bool(_content_tokens(text))


def prior_user_topic_from_messages(messages: list | None) -> str:
    """Return the previous Human message content (second-most-recent user turn)."""
    humans: list[str] = []
    for msg in messages or []:
        role = getattr(msg, "type", None)
        content = getattr(msg, "content", None)
        if role == "human" and isinstance(content, str) and content.strip():
            humans.append(content.strip())
        elif isinstance(msg, dict) and msg.get("role") == "user":
            c = str(msg.get("content") or "").strip()
            if c:
                humans.append(c)
    if len(humans) >= 2:
        return humans[-2]
    return ""


def should_isolate_turn(
    latest: str,
    *,
    prior_user: str = "",
    topic_lock: str = "",
    reset_pending: bool = False,
    has_session_contract: bool = False,
) -> bool:
    """Unified isolation decision — isolate unless proven strong follow-up.

    Default when prior context exists: isolate. Only clear follow-ups
    (affirmatives, short expand requests, pronoun+short without a new subject)
    keep context. Arbitrary new topic pairs must never bleed.

    When ``has_session_contract`` is True and the query is document-deictic
    ("this agreement", "under this NDA", …), do **not** isolate — the user is
    continuing work on the uploaded contract.
    """
    if has_session_contract and is_document_deictic_followup(latest):
        return False
    if reset_pending or is_topic_change_signal(latest) or is_self_contained_new_topic(latest):
        return True
    if is_strong_follow_up(latest):
        # Direction picker ("1", "option 2") has no topical tokens — never treat as disjoint.
        if is_direction_selection(latest):
            return False
        # Still isolate if the "follow-up" is actually disjoint from prior topic
        if prior_user and topics_are_disjoint(latest, prior_user):
            return True
        if topic_lock and topics_are_disjoint(latest, topic_lock):
            return True
        return False
    if prior_user and topics_are_disjoint(latest, prior_user):
        return True
    if topic_lock and topics_are_disjoint(latest, topic_lock):
        return True
    if is_default_isolate_query(latest):
        return True
    # Prefer false-positive isolation over topic hijack when prior exists
    if prior_user or topic_lock:
        return True
    return False


def is_self_contained_new_topic(query: str) -> bool:
    """True when the query is understandable in isolation as a new legal question."""
    text = (query or "").strip()
    if not text:
        return False
    if is_topic_change_signal(text):
        return True
    if _SECTION_ACT_RE.search(text):
        return True
    if _NAMED_CODE_QUERY_RE.search(text) and len(text.split()) >= 4:
        return True
    # Strong follow-ups are never self-contained new topics
    if is_strong_follow_up(text) and not _SELF_CONTAINED_RE.match(text):
        return False
    if _SELF_CONTAINED_RE.match(text):
        return True
    # Short definitional questions without strong follow-up signals
    if len(text.split()) <= 16 and _CORE_SUBJECT_RE.search(text):
        if not is_strong_follow_up(text):
            return True
    # Landlord/tenant / employment / ESOP / procedural / commercial scenarios
    if re.search(
        r"\b(landlord|tenant|security\s+deposit|rent|evict(?:ion)?|"
        r"director(?:s)?|shareholder(?:s)?|cheque|dishonou?r|"
        r"maternity|esop|unvested|change\s+of\s+control|"
        r"share\s+purchase|terminat(?:e|ed|ion)|pregnant|"
        r"adjournment|video\s*-?\s*conferenc|guarantor|guarantee|"
        r"court\s*-?\s*fee|liquidated\s+damages|moratorium|"
        r"software\s+patent|bonus|salary|payment\s+and\s+settlement|"
        r"indemnif|force\s+majeure|due\s+diligence|"
        r"implead|resident\s+director|angel\s+tax)\b",
        text,
        re.IGNORECASE,
    ) and not is_strong_follow_up(text):
        return True
    try:
        from research_agent.statute_knowledge import is_business_scenario_new_topic

        if is_business_scenario_new_topic(text) and not is_strong_follow_up(text):
            return True
    except Exception:  # noqa: BLE001
        pass
    return False


def is_topic_change_signal(query: str) -> bool:
    """True when the user explicitly asks to switch to a different matter."""
    return bool(_TOPIC_CHANGE_RE.search(query or ""))


def extract_topic_lock(query: str) -> str:
    """Extract TOPIC_LOCK core subject from the current message only."""
    text = (query or "").strip()
    if not text:
        return ""

    section_act = _SECTION_ACT_RE.search(text)
    if section_act:
        if section_act.group(1) and section_act.group(2):
            return f"{section_act.group(2).strip()} Section {section_act.group(1).strip()}"
        if section_act.group(3) and section_act.group(4):
            return f"{section_act.group(3).strip()} Section {section_act.group(4).strip()}"

    named = _NAMED_CODE_QUERY_RE.search(text)
    core = extract_core_subject(text)
    parts: list[str] = []
    if named:
        parts.append(named.group(1).strip())
    if core:
        parts.append(core)
    if parts:
        # de-dupe while preserving order
        seen: set[str] = set()
        ordered: list[str] = []
        for part in parts:
            key = part.lower()
            if key not in seen:
                seen.add(key)
                ordered.append(part)
        return ", ".join(ordered)

    # Fallback: first ~12 content words
    words = [w for w in re.findall(r"[A-Za-z0-9\(\)\-]+", text) if w.lower() not in {
        "a", "an", "the", "of", "to", "for", "in", "on", "my", "is", "what", "under",
    }]
    return " ".join(words[:12])


def extract_core_subject(query: str) -> str | None:
    """Extract the core legal subject from definitional queries."""
    match = _CORE_SUBJECT_RE.search(query or "")
    if not match:
        section_act = _SECTION_ACT_RE.search(query or "")
        if section_act:
            if section_act.group(1) and section_act.group(2):
                return f"{section_act.group(2).strip()} section {section_act.group(1)}".lower()
            if section_act.group(3) and section_act.group(4):
                return f"{section_act.group(3).strip()} section {section_act.group(4)}".lower()
        return None
    subject = match.group(1).strip().lower()
    subject = re.sub(r"\s+to\s+a\s+.*$", "", subject)
    subject = re.sub(r"\s+for\s+a\s+.*$", "", subject)
    return subject.strip() or None


def extract_named_codes(query: str) -> list[str]:
    """Return canonical named-code keys explicitly present in the query."""
    text = (query or "").lower()
    found: list[str] = []
    for key, aliases in _NAMED_CODES.items():
        if any(alias in text for alias in (key, *aliases)):
            # Only treat as "named" when the query explicitly mentions the code
            # or a clear alias — not when we only match downstream topic words.
            if key in text or any(a in text for a in aliases if a != key):
                if re.search(rf"\b{re.escape(key)}\b", text) or any(
                    alias in text for alias in aliases if len(alias) > 3
                ):
                    found.append(key)
    # Deduplicate while preserving order
    seen: set[str] = set()
    out: list[str] = []
    for item in found:
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out


def named_code_engaged(query: str, response: str) -> bool:
    """True when every explicitly named modern code appears in the response."""
    codes = extract_named_codes(query)
    if not codes:
        return True
    response_lower = (response or "").lower()
    for code in codes:
        # Skip topic keys that are not modern-code abbreviations
        if code in {"ni act", "companies act", "arbitration"}:
            continue
        aliases = _NAMED_CODES.get(code, (code,))
        if not any(alias in response_lower for alias in (code, *aliases)):
            logger.critical(
                "NAMED_CODE_MISS: query named '%s' but response does not engage it",
                code,
            )
            return False
        # Hard fail if response only discusses predecessor and never the named code
        preds = _PREDECESSOR_WHEN_NAMED.get(code, ())
        if preds and any(p in response_lower for p in preds):
            if not any(alias in response_lower for alias in aliases):
                return False
    return True


def response_has_wrong_topic_markers(query: str, response: str) -> bool:
    """True when response contains known off-topic contamination markers."""
    query_lower = (query or "").lower()
    response_lower = (response or "").lower()
    for topic_key, markers in _WRONG_TOPIC_MARKERS.items():
        if topic_key not in query_lower:
            continue
        for marker in markers:
            if marker in response_lower and marker not in query_lower:
                logger.critical(
                    "WRONG_TOPIC_MARKER: query about '%s' but response contains '%s'",
                    topic_key,
                    marker,
                )
                return True
    return False


def response_has_fabricated_institutions(response: str) -> bool:
    """True when known fabricated institutional names appear."""
    response_lower = (response or "").lower()
    for name in _FABRICATED_INSTITUTIONS:
        if name in response_lower:
            logger.critical("FABRICATED_INSTITUTION: '%s' found in response", name)
            return True
    return False


_ALIGNMENT_STOP = frozenset(
    {
        "the", "and", "for", "with", "from", "that", "this", "what", "when", "will",
        "our", "are", "is", "to", "of", "a", "an", "in", "on", "at", "by", "or",
        "we", "can", "has", "have", "was", "be", "as", "if", "not", "about",
        "under", "india", "indian", "law", "legal", "please", "tell", "me",
        # Generic statute words that appear in every Act/section discussion —
        # do not count them as topic engagement.
        "act", "code", "section", "rule", "order", "court", "supreme",
    }
)


def validate_topic_alignment(query: str, response: str, *, min_overlap: float = 0.08) -> bool:
    """Generalized topic alignment — token overlap of TOPIC_LOCK vs response opening.

    Complements curated ``_WRONG_TOPIC_MARKERS`` so novel topic pairs still fail
    closed when the answer never engages the query's core subject.
    """
    topic_lock = extract_topic_lock(query)
    if not topic_lock:
        return True
    # Prefer opening + first headings — contamination often appears early
    opening = (response or "")[:1200]
    lock_tokens = {
        t for t in _content_tokens(topic_lock) if t not in _ALIGNMENT_STOP
    }
    resp_tokens = {
        t for t in _content_tokens(opening) if t not in _ALIGNMENT_STOP
    }
    if not lock_tokens:
        return True
    # Strong tokens (length > 3 or digits) that must appear
    strong = {t for t in lock_tokens if len(t) > 3 or t.isdigit()}
    check = strong or lock_tokens
    hits = check & resp_tokens
    if hits:
        return True
    # Jaccard fallback on full lock vs opening (with generic tokens removed)
    if resp_tokens:
        overlap = len(lock_tokens & resp_tokens) / max(1, len(lock_tokens | resp_tokens))
        if overlap >= min_overlap:
            return True
    logger.critical(
        "TOPIC_ALIGNMENT_FAIL: TOPIC_LOCK='%s' has no token overlap with response opening",
        topic_lock,
    )
    return False


def validate_response_matches_query(query: str, response: str) -> bool:
    """Return False if the response clearly fails to address the query's TOPIC_LOCK."""
    if not (response or "").strip():
        return False

    if response_has_fabricated_institutions(response):
        return False

    if response_has_wrong_topic_markers(query, response):
        return False

    try:
        from research_agent.statute_knowledge import validate_statute_knowledge

        if not validate_statute_knowledge(query, response):
            return False
    except Exception:  # noqa: BLE001
        pass

    try:
        from research_agent.myth_validation import validate_myth_structure

        if not validate_myth_structure(query, response):
            return False
    except Exception:  # noqa: BLE001
        pass

    try:
        from research_agent.citation_domain import (
            response_has_domain_mismatched_citations,
        )

        if response_has_domain_mismatched_citations(query, response):
            return False
    except Exception:  # noqa: BLE001
        pass

    try:
        from research_agent.holding_validation import holdings_are_consistent

        if not holdings_are_consistent(query, response):
            return False
    except Exception:  # noqa: BLE001
        pass

    if not named_code_engaged(query, response):
        return False

    if not validate_topic_alignment(query, response):
        return False

    return True


def enforce_new_topic_brief(brief: str, query: str) -> str:
    """Force a self-contained query onto a fresh-topic brief with explicit guards."""
    if not is_self_contained_new_topic(query) and not is_topic_change_signal(query):
        return brief

    lines = [ln for ln in brief.splitlines() if ln.strip()]
    filtered: list[str] = []
    for ln in lines:
        upper = ln.upper()
        if upper.startswith("TURN_TYPE: FOLLOW_UP"):
            continue
        if "PRIOR CONTEXT:" in upper and "none" not in ln.lower():
            continue
        if "USER ACCEPTED THE OFFER:" in upper:
            continue
        filtered.append(ln)

    core = extract_topic_lock(query) or extract_core_subject(query) or query.strip()
    if not any(ln.upper().startswith("RETRIEVAL_MODE:") for ln in filtered):
        # Prefer retrieval for statute/section questions
        mode = "2" if re.search(r"\bsection\s+\d+", query or "", re.IGNORECASE) else "1"
        filtered.insert(0, f"RETRIEVAL_MODE: {mode}")

    if not any(ln.upper().startswith("TOPIC_LOCK:") for ln in filtered):
        filtered.append(f"TOPIC_LOCK: {core}")
    if not any(ln.upper().startswith("ANSWERING:") for ln in filtered):
        filtered.append(f"ANSWERING: {query.strip()}")
    if not any(ln.upper().startswith("NOT ANSWERING:") for ln in filtered):
        filtered.append(
            "NOT ANSWERING: any prior conversation topic unrelated to "
            f"{core} — do not substitute a different legal question"
        )
    if not any(ln.upper().startswith("IN CONTEXT OF:") for ln in filtered):
        filtered.append("IN CONTEXT OF: none — self-contained new topic")
    if not any(ln.upper().startswith("PRIOR_CONTEXT:") for ln in filtered):
        filtered.append("PRIOR_CONTEXT: none")

    named = extract_named_codes(query)
    modern = [c for c in named if c in {"bns", "bnss", "bsa", "dpdp", "ibc"}]
    if modern and not any(ln.upper().startswith("NAMED_CODE:") for ln in filtered):
        filtered.append(
            "NAMED_CODE: "
            + ", ".join(modern)
            + " — answer PRIMARY in this code; predecessor codes only as secondary mapping"
        )

    return "\n".join(filtered)


def strip_fabricated_institutions(content: str) -> str:
    """Remove known fabricated institutional names from a response."""
    result = content or ""
    for name in _FABRICATED_INSTITUTIONS:
        result = re.sub(re.escape(name), "[unverified body removed]", result, flags=re.IGNORECASE)
    return result
