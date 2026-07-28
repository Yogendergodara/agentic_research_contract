"""Quote validation helpers for section-first LLM compare."""

from __future__ import annotations

import re
from dataclasses import dataclass

from document_core.schemas.compliance import ComplianceStatus, Severity
from document_core.services.quote_match import quote_matches

from review_agent.schemas.compliance_llm import ComplianceLLMResult

QUOTE_VALIDATE_DOWNGRADE_MARKER = "Downgraded: model quotes were not exact substrings"

# G2c: content-token overlap for bound-section policy-quote populate.
_TOKEN_RE = re.compile(r"[a-z0-9]+", re.IGNORECASE)
_STOPWORDS = frozenset(
    {
        "a",
        "an",
        "the",
        "and",
        "or",
        "of",
        "to",
        "in",
        "on",
        "for",
        "with",
        "by",
        "as",
        "at",
        "from",
        "is",
        "are",
        "was",
        "were",
        "be",
        "been",
        "being",
        "this",
        "that",
        "these",
        "those",
        "it",
        "its",
        "shall",
        "will",
        "may",
        "must",
        "not",
        "no",
        "any",
        "all",
        "such",
        "under",
        "into",
        "than",
        "then",
        "if",
        "else",
        "when",
        "where",
        "which",
        "who",
        "whom",
        "whose",
        "have",
        "has",
        "had",
        "do",
        "does",
        "did",
        "can",
        "could",
        "should",
        "would",
        "per",
        "via",
        "within",
        "without",
        "between",
        "among",
        "each",
        "other",
        "also",
        "only",
        "more",
        "most",
        "some",
        "than",
        "so",
        "than",
        "but",
        "about",
        "above",
        "after",
        "before",
        "during",
        "through",
        "over",
        "under",
        "again",
        "further",
        "once",
        "here",
        "there",
        "how",
        "what",
        "why",
        "party",
        "parties",
        "agreement",
        "section",
        "clause",
        "policy",
        "contract",
    }
)
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+|\n+")

_ALIGNMENT_RATIONALE = re.compile(
    r"(?i)\b("
    r"aligns? with|explicitly aligns|incorporat(?:es|ion)|no material deviation|"
    r"no deviation|satisfies|adopted by reference|consistent with|complies with|"
    r"matches the policy|explicitly supports|treated as compliant"
    r")\b"
)


def truncate_section(text: str, max_chars: int) -> str:
    """Truncate long sections without breaking mid-word when possible."""
    cleaned = text.strip()
    if len(cleaned) <= max_chars:
        return cleaned
    cut = cleaned[:max_chars]
    if "\n\n" in cut:
        cut = cut.rsplit("\n\n", 1)[0]
    elif " " in cut:
        cut = cut.rsplit(" ", 1)[0]
    return cut + "\n\n[truncated]"


def quote_is_substring(quote: str, haystack: str) -> bool:
    return quote_matches(quote, haystack)


def allows_compliant_without_policy_quote(
    status: ComplianceStatus,
    rationale: str,
    *,
    contract_ok: bool,
) -> bool:
    """COMPLIANT findings may omit policy_quote when contract grounds alignment."""
    return (
        status == ComplianceStatus.COMPLIANT
        and contract_ok
        and bool(_ALIGNMENT_RATIONALE.search(rationale or ""))
    )


def allows_empty_policy_quote(
    status: ComplianceStatus,
    rationale: str,
    *,
    contract_ok: bool,
) -> bool:
    return allows_compliant_without_policy_quote(
        status, rationale, contract_ok=contract_ok
    )


def anchor_quote_in_haystack(
    candidate: str,
    haystack: str,
    *,
    min_tokens: int = 8,
    overlap_threshold: float = 0.8,
) -> str:
    """Find a verbatim haystack span that best matches a paraphrased candidate quote."""
    cleaned = (candidate or "").strip()
    if not cleaned or not (haystack or "").strip():
        return ""
    if quote_is_substring(cleaned, haystack):
        return cleaned

    cand_tokens = cleaned.split()
    if len(cand_tokens) < 3:
        return ""

    hay_words = haystack.split()
    if len(hay_words) < len(cand_tokens):
        return ""

    cand_set = {t.lower() for t in cand_tokens}
    required_overlap = min(min_tokens, len(cand_tokens))
    best_span = ""
    best_ratio = 0.0

    for window_size in range(len(cand_tokens), min(len(cand_tokens) + 4, len(hay_words)) + 1):
        for start in range(len(hay_words) - window_size + 1):
            window = hay_words[start : start + window_size]
            window_set = {w.lower() for w in window}
            overlap = len(cand_set & window_set) / len(cand_set)
            if overlap > best_ratio:
                best_ratio = overlap
                best_span = " ".join(window)

    if best_ratio >= overlap_threshold and len(best_span.split()) >= min(3, required_overlap):
        if quote_is_substring(best_span, haystack):
            return best_span
    return ""


def validate_and_normalize_quotes(
    result: ComplianceLLMResult,
    *,
    contract_text: str,
    policy_text: str,
    quote_stats: dict[str, int] | None = None,
    anchor_enabled: bool = True,
    preserve_non_compliant_on_quote_fail: bool = False,
) -> ComplianceLLMResult:
    """Ensure quotes are verbatim substrings; anchor paraphrases before downgrade."""
    contract_ok = quote_is_substring(result.contract_quote, contract_text)
    if not contract_ok and result.contract_quote and anchor_enabled:
        anchored = anchor_quote_in_haystack(result.contract_quote, contract_text)
        if anchored:
            contract_ok = True
            result = result.model_copy(update={"contract_quote": anchored})
            if quote_stats is not None:
                quote_stats["compare_quote_anchored"] = quote_stats.get("compare_quote_anchored", 0) + 1

    if not (policy_text or "").strip():
        policy_ok = not (result.policy_quote or "").strip()
    else:
        policy_ok = quote_is_substring(result.policy_quote, policy_text)
        if not policy_ok and result.policy_quote and anchor_enabled:
            anchored = anchor_quote_in_haystack(result.policy_quote, policy_text)
            if anchored:
                policy_ok = True
                result = result.model_copy(update={"policy_quote": anchored})
                if quote_stats is not None:
                    quote_stats["compare_quote_anchored"] = quote_stats.get("compare_quote_anchored", 0) + 1

    if result.status in (ComplianceStatus.COMPLIANT, ComplianceStatus.NON_COMPLIANT):
        if allows_compliant_without_policy_quote(
            result.status,
            result.rationale,
            contract_ok=contract_ok,
        ):
            if not policy_ok:
                result = result.model_copy(update={"policy_quote": ""})
            policy_ok = True
        if not contract_ok or not policy_ok:
            if (
                preserve_non_compliant_on_quote_fail
                and result.status == ComplianceStatus.NON_COMPLIANT
                and contract_ok
            ):
                return result.model_copy(
                    update={
                        "contract_quote": result.contract_quote if contract_ok else "",
                        "policy_quote": result.policy_quote if policy_ok else "",
                        "rationale": (
                            f"{result.rationale} "
                            f"({QUOTE_VALIDATE_DOWNGRADE_MARKER}; status preserved.)"
                        )[:2000],
                    }
                )
            return ComplianceLLMResult(
                status=ComplianceStatus.INCONCLUSIVE,
                severity=Severity.IMPORTANT,
                contract_quote=result.contract_quote if contract_ok else "",
                policy_quote=result.policy_quote if policy_ok else "",
                rationale=(
                    f"{result.rationale} "
                    f"({QUOTE_VALIDATE_DOWNGRADE_MARKER} of the provided sections.)"
                )[:2000],
                confidence=result.confidence,
            )
    else:
        if result.contract_quote and not contract_ok:
            result = result.model_copy(update={"contract_quote": ""})
        if result.policy_quote and not policy_ok:
            result = result.model_copy(update={"policy_quote": ""})

    return result


@dataclass(frozen=True)
class PolicyQuotePopulateResult:
    """Outcome of G2c bound-section policy-quote populate."""

    quote: str
    populated: bool
    skip_reason: str | None = None


def _content_tokens(text: str) -> set[str]:
    return {
        t.lower()
        for t in _TOKEN_RE.findall(text or "")
        if len(t) > 1 and t.lower() not in _STOPWORDS
    }


def _split_policy_spans(haystack: str) -> list[str]:
    """Sentence-like spans, then non-empty paragraphs as longer candidates."""
    cleaned = (haystack or "").strip()
    if not cleaned:
        return []
    spans: list[str] = []
    seen: set[str] = set()
    for part in _SENTENCE_SPLIT_RE.split(cleaned):
        span = part.strip()
        if len(span) < 3:
            continue
        key = span.lower()
        if key not in seen:
            seen.add(key)
            spans.append(span)
    for para in re.split(r"\n\s*\n+", cleaned):
        span = " ".join(para.split())
        if len(span) < 3:
            continue
        key = span.lower()
        if key not in seen:
            seen.add(key)
            spans.append(span)
    return spans


def _expand_fragment_in_haystack(
    fragment: str,
    haystack: str,
    *,
    min_chars: int,
    prefer_chars: int,
) -> str:
    """Expand a known substring fragment to a counsel-usable verbatim span."""
    frag = (fragment or "").strip()
    if len(frag) < 3 or not (haystack or "").strip():
        return ""
    if not quote_is_substring(frag, haystack):
        anchored = anchor_quote_in_haystack(frag, haystack)
        if not anchored or not quote_is_substring(anchored, haystack):
            return ""
        frag = anchored

    # Prefer the sentence/paragraph that contains the fragment.
    frag_l = frag.lower()
    containing = [
        s for s in _split_policy_spans(haystack) if frag_l in s.lower()
    ]
    if containing:
        long_enough = [s for s in containing if len(s) >= prefer_chars]
        if long_enough:
            return min(long_enough, key=len)
        mid = [s for s in containing if len(s) >= min_chars]
        if mid:
            return min(mid, key=len)

    if len(frag) >= min_chars and quote_is_substring(frag, haystack):
        return frag

    # Grow a word window around the fragment location until prefer/min chars.
    hay_words = haystack.split()
    frag_words = frag.split()
    if not hay_words or not frag_words:
        return frag if len(frag) >= min_chars else ""
    frag_join = " ".join(frag_words).lower()
    start_idx = -1
    for i in range(len(hay_words) - len(frag_words) + 1):
        window = " ".join(hay_words[i : i + len(frag_words)]).lower()
        if window == frag_join or frag_join in window:
            start_idx = i
            break
    if start_idx < 0:
        return frag if len(frag) >= min_chars else ""
    end_idx = start_idx + len(frag_words)
    while True:
        span = " ".join(hay_words[start_idx:end_idx])
        if len(span) >= prefer_chars and quote_is_substring(span, haystack):
            return span
        if end_idx >= len(hay_words) and start_idx <= 0:
            break
        if end_idx < len(hay_words):
            end_idx += 1
        elif start_idx > 0:
            start_idx -= 1
        else:
            break
    span = " ".join(hay_words[start_idx:end_idx])
    if len(span) >= min_chars and quote_is_substring(span, haystack):
        return span
    return frag if len(frag) >= min_chars else ""


def populate_bound_policy_quote(
    *,
    status: ComplianceStatus,
    policy_quote: str,
    policy_document_id: str,
    policy_section_id: str,
    bound_policy_text: str,
    claim_text: str,
    min_chars: int = 12,
    prefer_chars: int = 40,
    min_token_overlap: int = 2,
) -> PolicyQuotePopulateResult:
    """Populate empty/short policy_quote from the already-bound policy section only.

    G2c-R1: never invent text, never cross-hit shop. Caller must pass haystack from
    the hit matching both policy_document_id and policy_section_id. MCP verify is
    required downstream (do not skip grounding policy verify for populated quotes).
    """
    if status not in (ComplianceStatus.COMPLIANT, ComplianceStatus.NON_COMPLIANT):
        return PolicyQuotePopulateResult(quote=policy_quote or "", populated=False, skip_reason="status")

    existing = (policy_quote or "").strip()
    if len(existing) >= min_chars:
        return PolicyQuotePopulateResult(quote=existing, populated=False, skip_reason="already_sufficient")

    if not (policy_document_id or "").strip() or not (policy_section_id or "").strip():
        return PolicyQuotePopulateResult(quote=existing, populated=False, skip_reason="missing_binding")

    haystack = (bound_policy_text or "").strip()
    if not haystack:
        return PolicyQuotePopulateResult(quote=existing, populated=False, skip_reason="empty_haystack")
    if len(haystack) < min_chars:
        return PolicyQuotePopulateResult(quote=existing, populated=False, skip_reason="short_haystack")

    # Path 1: expand/anchor an existing short fragment that already sits in the section.
    if len(existing) >= 3:
        expanded = _expand_fragment_in_haystack(
            existing,
            haystack,
            min_chars=min_chars,
            prefer_chars=prefer_chars,
        )
        if expanded and len(expanded) >= min_chars and quote_is_substring(expanded, haystack):
            return PolicyQuotePopulateResult(quote=expanded, populated=True, skip_reason=None)

    claim_tokens = _content_tokens(claim_text)
    if len(claim_tokens) < min_token_overlap:
        return PolicyQuotePopulateResult(quote=existing, populated=False, skip_reason="low_overlap")

    # Sort key: higher overlap, prefer ≥prefer_chars, then shorter span (avoid whole-section).
    candidates: list[tuple[int, int, int, str]] = []
    for span in _split_policy_spans(haystack):
        if len(span) < min_chars:
            continue
        if not quote_is_substring(span, haystack):
            continue
        overlap = len(claim_tokens & _content_tokens(span))
        if overlap < min_token_overlap:
            continue
        prefer_bonus = 1 if len(span) >= prefer_chars else 0
        candidates.append((-overlap, -prefer_bonus, len(span), span))

    if not candidates:
        return PolicyQuotePopulateResult(quote=existing, populated=False, skip_reason="low_overlap")

    candidates.sort()
    best = candidates[0][3].strip()
    if len(best) < min_chars or not quote_is_substring(best, haystack):
        return PolicyQuotePopulateResult(quote=existing, populated=False, skip_reason="short_span")
    return PolicyQuotePopulateResult(quote=best, populated=True, skip_reason=None)


def validate_gap_item_quotes(
    result: ComplianceLLMResult,
    *,
    contract_text: str,
    anchor_enabled: bool = True,
) -> ComplianceLLMResult:
    """Validate contract quotes for gap LLM output (no policy text)."""
    contract_ok = quote_is_substring(result.contract_quote, contract_text)
    if not contract_ok and result.contract_quote and anchor_enabled:
        anchored = anchor_quote_in_haystack(result.contract_quote, contract_text)
        if anchored:
            contract_ok = True
            result = result.model_copy(update={"contract_quote": anchored})

    if result.status == ComplianceStatus.NON_COMPLIANT and not contract_ok:
        return ComplianceLLMResult(
            status=ComplianceStatus.INCONCLUSIVE,
            severity=Severity.IMPORTANT,
            contract_quote=result.contract_quote if contract_ok else "",
            policy_quote="",
            rationale=(
                f"{result.rationale} "
                "(Downgraded: contract quote was not an exact substring.)"
            )[:2000],
            confidence=result.confidence,
        )
    if result.contract_quote and not contract_ok:
        result = result.model_copy(update={"contract_quote": ""})
    return result
