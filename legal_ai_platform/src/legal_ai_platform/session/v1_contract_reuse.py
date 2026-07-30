"""V1 chat: persist uploaded contract text on session matter and reuse on follow-ups."""

from __future__ import annotations

import logging
import re
from typing import Any

from legal_ai_platform.models.agent import AgentRequest
from legal_ai_platform.session.models import SessionState
from legal_ai_platform.session.service import SessionService

logger = logging.getLogger(__name__)

# Determiners that refer to the uploaded doc (incl. common typos of "his"/"this").
_DOC_DET = r"(?:this|the|his|her|that|our|my|said|hihs|hsi|ths|htis)"

# Doc nouns + frequent misspellings of contract/agreement (explicit list only).
_DOC_NOUN = (
    r"(?:contract|conrtact|contrcat|contrat|agreements?|agrement|agreemnt|"
    r"nda|msa|sow|document|pdf|file|attachment)"
)

# Explicit chat typos only — never fuzzy-match arbitrary tokens.
_QUERY_TYPO_FIXES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bconrtact\b", re.IGNORECASE), "contract"),
    (re.compile(r"\bcontrcat\b", re.IGNORECASE), "contract"),
    (re.compile(r"\bcontrat\b", re.IGNORECASE), "contract"),
    (re.compile(r"\bagrement\b", re.IGNORECASE), "agreement"),
    (re.compile(r"\bagreemnt\b", re.IGNORECASE), "agreement"),
    (re.compile(r"\bhihs\b", re.IGNORECASE), "his"),
    (re.compile(r"\bhsi\b", re.IGNORECASE), "his"),
    (re.compile(r"\bhtis\b", re.IGNORECASE), "this"),
    (re.compile(r"\bths\b", re.IGNORECASE), "this"),
)

# Statute / constitution research — must NOT steal session-doc follow-ups.
_STATUTE_RESEARCH_RE = re.compile(
    r"\b("
    r"constitution|article\s+\d+|ipc\b|bns\b|bnss\b|crpc\b|bsa\b|"
    r"indian\s+penal|supreme\s+court|high\s+court|"
    r"section\s+\d+\s+of|"
    r"contract\s+law|law\s+of\s+contract"
    r")\b",
    re.IGNORECASE,
)

# Document deixis — "this/the/his agreement/contract/…" without a new upload.
_DOC_DEICTIC_RE = re.compile(
    rf"\b("
    rf"{_DOC_DET}\s+{_DOC_NOUN}|"
    rf"under\s+{_DOC_DET}\s+(?:agreement|contract|nda|conrtact)|"
    rf"in\s+{_DOC_DET}\s+(?:agreement|contract|nda|conrtact)|"
    rf"attached|uploaded"
    rf")\b",
    re.IGNORECASE,
)

# Whole-document summary / explain language (stay on SummaryAgent).
_WHOLE_DOC_SUMMARY_RE = re.compile(
    rf"\b("
    rf"summarize|summarise|summary|summerize|"
    rf"what\s+is\s+{_DOC_DET}\s+{_DOC_NOUN}|"
    rf"what\s+does\s+(?:this|it|{_DOC_DET})\s+{_DOC_NOUN}?\s*(?:contain|say)|"
    rf"tell\s+me\s+about\s+{_DOC_DET}\s+{_DOC_NOUN}|"
    rf"explain\s+(?:me\s+)?(?:about\s+)?{_DOC_DET}\s+{_DOC_NOUN}|"
    rf"explain\s+{_DOC_NOUN}|"
    rf"see\s+(?:this\s+)?{_DOC_NOUN}|"
    rf"key\s+points|main\s+points|gist|recap|tl;?dr"
    rf")\b",
    re.IGNORECASE,
)

# Clause / definition Q&A → Review Case 1.
_CLAUSE_QA_RE = re.compile(
    r"\b("
    r"confidential|confidentiality|obligation|obligations|clause|section|"
    r"penalty|termination|governing\s+law|jurisdiction|liability|"
    r"indemnit\w*|retention|breach|notice|definition|defined|"
    r"what\s+(information|data)|"
    r"who\s+(must|shall|is)|"
    r"how\s+long|"
    r"is\s+.+\s+(required|prohibited|allowed|permitted)|"
    rf"does\s+{_DOC_DET}\s+(?:agreement|contract|nda|conrtact)"
    r")\b",
    re.IGNORECASE,
)


def normalize_contract_followup_query(query: str) -> str:
    """Apply explicit typo fixes before deixis / summary matching."""
    text = (query or "").strip()
    if not text:
        return ""
    for pattern, repl in _QUERY_TYPO_FIXES:
        text = pattern.sub(repl, text)
    return text


def looks_like_statute_research(query: str) -> bool:
    """True when the user is asking about law/statute, not the uploaded doc."""
    return bool(_STATUTE_RESEARCH_RE.search(normalize_contract_followup_query(query)))


def is_doc_deictic_query(query: str) -> bool:
    return bool(_DOC_DEICTIC_RE.search(normalize_contract_followup_query(query)))


def is_whole_doc_summary_query(query: str) -> bool:
    text = normalize_contract_followup_query(query)
    if not text:
        return False
    # "explain the contract not article" is still a doc ask — strip trailing
    # "not article/not the article" noise before matching when present.
    cleaned = re.sub(
        r"\bnot\s+(?:the\s+)?articles?\b.*$",
        "",
        text,
        flags=re.IGNORECASE,
    ).strip() or text
    return bool(_WHOLE_DOC_SUMMARY_RE.search(cleaned))


def is_contract_clause_qa_query(query: str) -> bool:
    """True for clause/definition questions (prefer Case 1 over whole-doc summary)."""
    text = normalize_contract_followup_query(query)
    if not text:
        return False
    if looks_like_statute_research(text):
        # Clause words like "section" appear in statute asks — do not force Case 1.
        if not is_doc_deictic_query(text):
            return False
    if is_whole_doc_summary_query(text) and not _CLAUSE_QA_RE.search(text):
        return False
    return bool(_CLAUSE_QA_RE.search(text)) or (
        is_doc_deictic_query(text) and not is_whole_doc_summary_query(text)
    )


def is_session_contract_followup(query: str) -> bool:
    """Any follow-up that should stay on the uploaded session contract (not Research)."""
    if looks_like_statute_research(query) and not is_doc_deictic_query(query):
        return False
    return (
        is_whole_doc_summary_query(query)
        or is_doc_deictic_query(query)
        or is_contract_clause_qa_query(query)
    )


def extract_upload_title(uploaded_files: list[Any] | None) -> str | None:
    if not uploaded_files:
        return None
    for item in uploaded_files:
        if not isinstance(item, dict):
            continue
        for key in ("filename", "name", "title", "original_filename"):
            value = item.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()[:500]
    return None


def cap_contract_text(text: str | None, max_chars: int) -> str | None:
    raw = (text or "").strip()
    if not raw:
        return None
    if max_chars > 0 and len(raw) > max_chars:
        return raw[:max_chars]
    return raw


def load_session_state(
    session_service: SessionService | None,
    *,
    session_id: str,
    tenant_id: str | None,
) -> SessionState | None:
    if session_service is None or not session_id:
        return None
    tenant = (tenant_id or "").strip() or "default"
    try:
        return session_service.load_or_create(session_id, tenant)
    except Exception:  # noqa: BLE001
        logger.exception(
            "v1_contract_reuse load_failed session_id=%s tenant_id=%s",
            session_id,
            tenant,
        )
        return None


def persist_upload_to_matter(
    session_service: SessionService | None,
    state: SessionState | None,
    *,
    uploaded_text: str | None,
    uploaded_files: list[Any] | None,
    max_chars: int,
) -> SessionState | None:
    """Persist extract as matter.contract_text when the user uploads a document."""
    if session_service is None or state is None:
        return state
    capped = cap_contract_text(uploaded_text, max_chars)
    if not capped:
        return state
    title = extract_upload_title(uploaded_files)
    request = AgentRequest(
        query="",
        session_id=state.thread_id,
        tenant_id=state.tenant_id,
        contract_text=capped,
        contract_title=title,
        context={"contract_text": capped, "contract_title": title or ""},
    )
    try:
        session_service.capture_matter_from_request(state, request)
        session_service.persist(state)
        logger.info(
            "matter_contract_persisted session_id=%s tenant_id=%s chars=%d title=%r",
            state.thread_id,
            state.tenant_id,
            len(capped),
            title,
        )
    except Exception:  # noqa: BLE001
        logger.exception(
            "v1_contract_reuse persist_failed session_id=%s",
            state.thread_id,
        )
    return state


def matter_contract_text(state: SessionState | None) -> str | None:
    if state is None:
        return None
    text = (state.matter.contract_text or "").strip()
    return text or None


def prepare_reuse_context(
    *,
    enabled: bool,
    session_service: SessionService | None,
    session_id: str,
    tenant_id: str | None,
    query: str,
    uploaded_files: list[Any] | None,
    uploaded_text: str | None,
    max_chars: int,
) -> dict[str, Any]:
    """Load/persist matter and return flags for orchestration + routing.

    Returns keys: session_state, session_contract_text, has_session_contract,
    reused_contract, effective_uploaded_file.
    """
    empty = {
        "session_state": None,
        "session_contract_text": None,
        "has_session_contract": False,
        "reused_contract": False,
        "effective_uploaded_file": bool(uploaded_files),
    }
    if not enabled:
        return empty

    state = load_session_state(
        session_service, session_id=session_id, tenant_id=tenant_id
    )
    if uploaded_text:
        state = persist_upload_to_matter(
            session_service,
            state,
            uploaded_text=uploaded_text,
            uploaded_files=uploaded_files,
            max_chars=max_chars,
        )

    contract = matter_contract_text(state)
    has_contract = bool(contract)
    followup = is_session_contract_followup(query)
    reused = bool(has_contract and not uploaded_text and followup)
    if reused:
        logger.info(
            "matter_contract_reused session_id=%s tenant_id=%s chars=%d",
            session_id,
            tenant_id,
            len(contract or ""),
        )

    effective_upload = bool(uploaded_files) or (has_contract and followup)

    return {
        "session_state": state,
        "session_contract_text": contract,
        "has_session_contract": has_contract,
        "reused_contract": reused,
        "effective_uploaded_file": effective_upload,
    }
