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

_CONTINUATION_SIGNALS = re.compile(
    r"\b(that|this|it|those|these|same|above|earlier|previous|given that|"
    r"following|continue|elaborate|what about|does that|would that)\b",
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
    return {
        t.lower()
        for t in re.findall(r"[A-Za-z][A-Za-z0-9\-]{2,}", text or "")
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
    """True when the query looks like a follow-up referring to prior context."""
    return bool(_CONTINUATION_SIGNALS.search(query or ""))


def is_default_isolate_query(query: str) -> bool:
    """Prefer isolation over bleed for non-follow-up legal questions.

    If the query lacks continuation pronouns and has at least one content token,
    treat it as a fresh topic unless an upstream FOLLOW_UP classification applies.
    """
    text = (query or "").strip()
    if not text:
        return False
    if has_continuation_signals(text):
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
) -> bool:
    """Unified isolation decision for graph + platform (arbitrary topic pairs)."""
    if reset_pending or is_topic_change_signal(latest) or is_self_contained_new_topic(latest):
        return True
    if is_default_isolate_query(latest):
        # Still isolate when prior context exists and topics diverge, OR when
        # there is no prior context to continue from.
        if not prior_user and not topic_lock:
            return True
        if prior_user and topics_are_disjoint(latest, prior_user):
            return True
        if topic_lock and topics_are_disjoint(latest, topic_lock):
            return True
        # Fresh non-follow-up legal question: isolate even if Jaccard soft-overlaps
        # on generic tokens (court/act/section) — prefer false-positive isolation.
        if prior_user or topic_lock:
            if not has_continuation_signals(latest):
                return True
    elif prior_user and topics_are_disjoint(latest, prior_user):
        return True
    elif topic_lock and topics_are_disjoint(latest, topic_lock):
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
    if _CONTINUATION_SIGNALS.search(text) and not _SELF_CONTAINED_RE.match(text):
        return False
    if _SELF_CONTAINED_RE.match(text):
        return True
    # Short definitional questions without prior-context pronouns
    if len(text.split()) <= 16 and _CORE_SUBJECT_RE.search(text):
        if not _CONTINUATION_SIGNALS.search(text):
            return True
    # Landlord/tenant / employment / ESOP / procedural / commercial scenarios
    if re.search(
        r"\b(landlord|tenant|security\s+deposit|rent|evict(?:ion)?|"
        r"director(?:s)?|shareholder(?:s)?|cheque|dishonou?r|"
        r"maternity|esop|unvested|change\s+of\s+control|"
        r"share\s+purchase|terminat(?:e|ed|ion)|pregnant|"
        r"adjournment|video\s*-?\s*conferenc|guarantor|guarantee|"
        r"court\s*-?\s*fee|liquidated\s+damages|moratorium)\b",
        text,
        re.IGNORECASE,
    ) and not _CONTINUATION_SIGNALS.search(text):
        return True
    try:
        from deep_research_from_scratch.statute_knowledge import is_business_scenario_new_topic

        if is_business_scenario_new_topic(text) and not _CONTINUATION_SIGNALS.search(text):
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


def validate_response_matches_query(query: str, response: str) -> bool:
    """Return False if the response clearly fails to address the query's TOPIC_LOCK."""
    if not (response or "").strip():
        return False

    if response_has_fabricated_institutions(response):
        return False

    if response_has_wrong_topic_markers(query, response):
        return False

    try:
        from deep_research_from_scratch.statute_knowledge import validate_statute_knowledge

        if not validate_statute_knowledge(query, response):
            return False
    except Exception:  # noqa: BLE001
        pass

    try:
        from deep_research_from_scratch.myth_validation import validate_myth_structure

        if not validate_myth_structure(query, response):
            return False
    except Exception:  # noqa: BLE001
        pass

    try:
        from deep_research_from_scratch.citation_domain import (
            response_has_domain_mismatched_citations,
        )

        if response_has_domain_mismatched_citations(query, response):
            return False
    except Exception:  # noqa: BLE001
        pass

    if not named_code_engaged(query, response):
        return False

    topic_lock = extract_topic_lock(query)
    if not topic_lock:
        return True

    response_lower = (response or "").lower()
    lock_tokens = [
        w for w in re.findall(r"[a-z0-9]+", topic_lock.lower())
        if len(w) > 2 and w not in {"the", "and", "for", "under", "act", "section"}
    ]
    if not lock_tokens:
        return True

    # Require at least one strong token from the topic lock.
    strong = [t for t in lock_tokens if len(t) > 3 or t.isdigit()]
    check = strong or lock_tokens
    if any(token in response_lower for token in check):
        return True

    logger.critical(
        "WRONG TOPIC DETECTED: TOPIC_LOCK='%s' but response doesn't mention it",
        topic_lock,
    )
    return False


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
