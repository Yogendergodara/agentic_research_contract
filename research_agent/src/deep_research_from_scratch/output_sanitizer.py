"""Final user-facing output sanitization — strips internal metadata and artifacts."""

from __future__ import annotations

import html
import logging
import re

from deep_research_from_scratch.list_safety import strip_blank_list_items

logger = logging.getLogger(__name__)

_SPAN_TAG_RE = re.compile(r"<span[^>]*>(.*?)</span>", re.IGNORECASE | re.DOTALL)
_HTML_TAG_RE = re.compile(r"<[^>]{1,80}>")
_SCRAPER_META_RE = re.compile(
    r"·\s*(?:Primary authority|Full text retrieved|Secondary source|Snippet only|fetched|Not retrieved)\s*·",
    re.IGNORECASE,
)
_URL_BREADCRUMB_RE = re.compile(
    r"\b(?:indiankanoon\.org|indiacode\.nic\.in|digiscr\.sci\.gov\.in"
    r"|india\.gov\.in|nic\.in)\s*[>»/]\s*\S+",
    re.IGNORECASE,
)
_MOJIBAKE_MAP = [
    ("â\x80\x99", "'"),
    ("â\x80\x9c", '"'),
    ("â\x80\x9d", '"'),
    ("â\x80\x98", "'"),
    ("â\x80\xa6", "..."),
    ("â\x80\x93", "-"),
    ("â\x80\x94", "-"),
    ("\xc3\xa9", "e"),
    ("\xc3\xa0", "a"),
    ("\xc3\xb3", "o"),
]

# LLM debug / internal markers that must never reach users
_INVALID_SOURCE_TAG_RE = re.compile(
    r"\[INVALID\s+SOURCE\s+DETECTED\]",
    re.IGNORECASE,
)
_END_OF_RESPONSE_RE = re.compile(
    r"(?im)^(?:End of Response|END OF RESPONSE)\s*(?:#{1,6})?\s*$"
)
_TRAILING_HASH_JUNK_RE = re.compile(r"(?m)\n(?:#{2,}\s*)+\s*$")
_DEBUG_ALLCAPS_BRACKET_RE = re.compile(
    r"\[(?!(?:ESTABLISHED|LIKELY|UNCERTAIN|NOT FOUND|fetched|snippet only|"
    r"VERIFIED|illustrative)"
    r")[A-Z][A-Z0-9_\s\-]{3,}\]"
)
_GARBLED_LLM_ARTIFACT_RE = re.compile(
    r"\b(?:Fracture\s+LLM|BASE\s+SEUR\s*\d*)\b",
    re.IGNORECASE,
)

# Pattern group 1 — routing/classification metadata
_ROUTING_LINE_RE = re.compile(
    r"^.*(?:RETRIEVAL_MODE:|USER_INTENT:|OUTPUT_CONTRACT:|FORMAT_OVERRIDE:|"
    r"TURN_TYPE:|PERSONA REQUESTED:|REFRAME BRIEF|FOLLOW-UP BRIEF|"
    r"PRIOR CONTEXT:|DO NOT REPEAT:|ACTION:|FORMAT:|INSTRUCTION:).*$",
    re.IGNORECASE | re.MULTILINE,
)
_RETRIEVAL_MODE_HEADING_RE = re.compile(
    r"^#?\s*RETRIEVAL_MODE:\s*[123]\s*(?:[–—-]\s*.*)?$",
    re.IGNORECASE | re.MULTILINE,
)
_RETRIEVAL_MODE_INLINE_RE = re.compile(
    r"RETRIEVAL_MODE:\s*[123]\s*(?:[–—-]\s*[^\n]*)?",
    re.IGNORECASE,
)
_TURN_TYPE_INLINE_RE = re.compile(r"TURN_TYPE:\s*\S+", re.IGNORECASE)

# Pattern group 2 — fetch metadata
_SNIPPET_UNVERIFIED_RE = re.compile(r"\[snippet only\s*[—-]\s*unverified\]", re.IGNORECASE)
_INLINE_URL_RE = re.compile(r"https?://[^\s)>]+")

# Parenthesized fetch-status tags the LLM emits inline in prose, e.g. (fetched)
# or (snippet only — unverified). Strip from body only; footer is unaffected.
_FETCHED_TAG_RE = re.compile(
    r"\s*\(\s*(?:fetched|snippet\s+only[^)]{0,40}|access\s+denied[^)]{0,20})\s*\)",
    re.IGNORECASE,
)

# Pattern group 3 — broken references
_BROKEN_URL_RE = re.compile(r"https?://[a-zA-Z0-9.-]+\.\.(?:\s|$|[^\w])")
_TRUNCATED_URL_RE = re.compile(r"https?://[^\s)>]*\.\.(?:\s|$)")

# [label]() — citation where linkification found no URL (empty parens)
# Convert to plain label text so it renders cleanly rather than as a broken link.
_EMPTY_LINK_RE = re.compile(r"\[([^\]]{1,120})\]\(\s*\)")

# [label](https://… — URL truncated before the closing paren
_TRUNCATED_SCHEME_RE = re.compile(r"\[([^\]]{1,120})\]\(https?://[^)]{0,12}\)")

# Pattern group 4 — garbled Devanagari in English output
_GARBLED_DEVANAGARI_RE = re.compile(r"jftLV[^\s]{0,40}")

# Pattern group 5 — heading-level mode/retrieval annotations (extended)
_HEADING_MODE_RE = re.compile(
    r"\s*\(\s*(?:MODE\s*[123]\s*[–—-]\s*[^)]*"
    r"|(?:Conversational|Focused|Full\s+Memo)\s+Mode\s*[–—-]\s*RETRIEVAL_MODE\s*[123][^)]*"
    r"|Focused\s+Response"
    r"|RETRIEVAL_MODE[:\s]*[123]"
    r"|RETREIVAL_MODE[:\s]*[123])\s*\)",
    re.IGNORECASE,
)

# Pattern group 6 — inline risk/confidence/status tags
_RISK_TAG_RE = re.compile(
    r"\s*\[\s*(?:HIGH\s+RISK|MEDIUM\s+RISK|LOW\s+RISK|CRITICAL|Primary"
    r"|not\s+retrieved\s+but\s+cited\s+per\s+brief|snippet\s+only)\s*\]",
    re.IGNORECASE,
)

# Pattern group 7 — placeholder citation artifacts emitted by citation validator
_PLACEHOLDER_ARTIFACT_RE = re.compile(
    r"\s*(?:\[\s*\?\s*\]|\(\s*#\s*\)|\[\s*#\s*\]|\(\s*not\s+cited\s*\)|\(\s*not\s+retrieved\s*\))",
    re.IGNORECASE,
)

# Pattern group 8 — privilege/confidentiality labels
# Full-line form (label on its own line)
_PRIVILEGE_LINE_RE = re.compile(
    r"^[ \t]*(?:Attorney[-\s]Client\s+Privileged|Privileged\s+and\s+Confidential"
    r"|Without\s+Prejudice|Retention:\s*Attorney[-\s]Client\s+Privileged)[ \t]*$",
    re.IGNORECASE | re.MULTILINE,
)
# Inline form — only strip when wrapped in brackets/parens (acts as a label tag,
# not a natural phrase like "offer made without prejudice to other claims").
_PRIVILEGE_INLINE_RE = re.compile(
    r"\s*[\[(]\s*(?:Attorney[-\s]Client\s+Privileged|Privileged\s+and\s+Confidential"
    r"|Without\s+Prejudice|Retention:\s*Attorney[-\s]Client\s+Privileged)\s*[)\]]",
    re.IGNORECASE,
)

# Pattern group 9 — system prompt template content leaking into user-facing output
_SYSTEM_TEMPLATE_RE = re.compile(
    r"(?:\[\s*\]\s*(?:Definitional|Conceptual|Case-Specific|Regulatory)\b"
    r"|##\s+\d+\.\s+Research\s+Focus"
    r"|##\s+\d+\.\s+Retrieval\s+Mode"
    r"|Query\s+Type\s*\(Select\s+one\)"
    r"|##\s+\d+\.\s+Expected\s+Output\s+Structure"
    r"|##\s+\d+\.\s+Citation\s+Rules)",
    re.IGNORECASE,
)

# Pattern group 10 — technical infrastructure error strings that must never reach users
_INFRA_ERROR_RE = re.compile(
    r"RETRIEVAL_SERVER_URL|TAVILY_API_KEY|INDIANKANOON_API_KEY"
    r"|DuckDuckGo\s+rate.limit|Sources\s+found:\s+0\s+\(0\s+fetched"
    r"|api\.mistral\.ai|Rate\s+limit\s+exceeded"
    r"|The\s+read\s+operation\s+timed\s+out"
    r"|Error\s+response\s+42[0-9]",
    re.IGNORECASE,
)
_INFRA_ERROR_REPLACEMENT = (
    "[Retrieval temporarily unavailable — answer based on available knowledge. "
    "Verify independently before relying on this.]"
)

# Pattern group 10b — raw Python / orchestration errors leaked to users
_RAW_ERROR_RE = re.compile(
    r"Error:\s*Unknown tool type:.*"
    r"|'NoneType'\s+object\s+has\s+no\s+attribute\s+'research_brief'"
    r"|NoneType.*research_brief"
    r"|AttributeError:.*"
    r"|KeyError:.*"
    r"|TypeError:.*"
    r"|Traceback\s+\(most recent call last\)"
    r"|File\s+\"[^\"]+\.py\""
    r"|researchbrief"
    r"|research_brief\s*[=:]\s*None",
    re.IGNORECASE | re.DOTALL,
)
GRACEFUL_ERROR_MESSAGE = (
    "I encountered a technical issue while preparing your legal research answer. "
    "Please try again — if the problem persists, rephrase your question or start a "
    "new session.\n\n"
    "*This is AI-assisted legal research. Consult a qualified Indian lawyer for "
    "advice specific to your situation.*"
)

# Pattern group 13 — fabricated case citations (pattern-identified)
_FABRICATED_CASE_RE = re.compile(
    r"[^\n.!?]*(?:"
    r"M/?S\.?\s*XYZ\b"
    r"|XYZ\s+v(?:s)?\.?\s+ABC\b"
    r"|Amazon\s+Seller\s+Services\s+v\.?\s+Unknown\b"
    r"|Snapdeal\s+v\.?\s+Consumer\b"
    r"|Flipkart\s+v\.?\s+Consumer\b"
    r"|v\.?\s+Unknown\b"
    r"|\(Delhi\s+HC,\s*\d{4},\s*unretrieved\)"
    r"|\[web:\s*\*\]"
    r"|unretrieved\)"
    r")[^\n.!?]*[.!?]?",
    re.IGNORECASE,
)
_SELF_LABEL_TAG_RE = re.compile(
    r"\[Not\s+in\s+retrieved\s+sources(?:;\s*illustrative)?\]"
    r"|\[illustrative\]"
    r"|\[hypothetical\]"
    r"|\[example\s+only\]"
    r"|\[not\s+verified\]",
    re.IGNORECASE,
)
_GENERIC_NCDRC_CONSUMER_RE = re.compile(
    r"[A-Z][a-zA-Z\s&]+\s+v(?:s)?\.?\s+Consumer\s*\(\d{4}\)",
    re.IGNORECASE,
)

# Pattern group 11 — self-labeled fabricated citations
# Matches the sentence/fragment containing a prohibited self-annotation or placeholder party name.
_SELF_LABELED_FABRICATION_RE = re.compile(
    r"[^\n.!?]*(?:"
    r"\[Not\s+in\s+retrieved\s+sources(?:;\s*illustrative)?\]"
    r"|\[illustrative\]"
    r"|\[hypothetical\]"
    r"|\[example\s+only\]"
    r"|\[not\s+verified\]"
    r"|XYZ\s+(?:Pvt\.?\s+Ltd\.?|Corp\.?|Ltd\.?|Enterprises?)"
    r"|ABC\s+(?:Pvt\.?\s+Ltd\.?|Corp\.?|Enterprises?|Ltd\.?)"
    r"|(?:Company|Firm)\s+[AB]\b"
    r"|Mr\.\s+X\s+v\."
    r"|Ms\.\s+Y\s+v\."
    r")[^\n.!?]*[.!?]?",
    re.IGNORECASE,
)

# Pattern group 12 — suspicious fabricated circular/notification numbers
# (flagged inline for verification — may be legitimate, so never stripped)
_SUSPICIOUS_CIRCULAR_RE = re.compile(
    r"(?:No\.\s*1234|S\.O\.\s*1234|G\.S\.R\.\s*432|RBI/\d{4}-\d{2}/1234"
    r"|Circular\s+\d{2}/1234|¶\d+\.\d+(?!\s*https?)"
    # A calendar date masquerading as a notification/circular number
    # (e.g. "notification No. 2024-05-15") — real instruments use serial
    # formats like "No. 20/2024" or "S.O. 1234(E)", never bare dates.
    r"|(?:Notification|Circular|Order)\s+No\.?\s*\d{4}-\d{2}-\d{2}\b)",
    re.IGNORECASE,
)
_CIRCULAR_VERIFY_FLAG = " [Verify this circular number]"

# Pattern group 17 — retrieval-budget / redaction artifacts: internal notes about
# the researcher's own fetch limits, e.g. "[Redacted. Only source registry
# provided. Hard limit reached without additional fetched content.]"
_RETRIEVAL_BUDGET_ARTIFACT_RE = re.compile(
    r"\s*\[[^\]\n]{0,200}(?:Hard\s+limit\s+reached|Only\s+source\s+registry\s+provided"
    r"|retrieval\s+budget|fetch\s+budget|\bRedacted\b)[^\]\n]{0,200}\]",
    re.IGNORECASE,
)
# Unbracketed variant — strip just the phrase so surrounding prose survives.
_RETRIEVAL_BUDGET_PHRASE_RE = re.compile(
    r"[ \t]*Hard\s+limit\s+reached\s+without\s+additional\s+fetched\s+content\.?",
    re.IGNORECASE,
)

# Pattern group 14 — garbled search-URL fragments leaked into prose
# (search query remnants like "searchradio=", "Already Registered+", "+Rules,+2014")
_GARBLED_URL_FRAGMENT_RE = re.compile(
    r"Already\s+Registered\+[^)\n]*\)?"
    r"|searchradio=[^\s)]*"
    r"|\+Rules,\+\d{4}[^\s]*"
    r"|India\s+Code:\s*Already[^\n]*"
    r"|\d{4}GI\s*[-–—]\s*upload\.indiacode[^\s]*",
    re.IGNORECASE,
)
_GARBLED_URL_REPLACEMENT = "[Citation removed — garbled URL]"

# Platform names appearing in bare prose (outside [Label:n] citations) — log-only check.
_PLATFORM_IN_PROSE_RE = re.compile(
    r"(?<!\[)(?<!\()(?:Indian Kanoon|India Code|indiankanoon\.org|indiacode\.nic\.in)(?!\]|\))",
    re.IGNORECASE,
)

# Secondary assertion sweep — ordered list of (literal_substring, replacement) pairs.
# Catches any metadata string that escaped the regex pattern groups above.
_METADATA_SECONDARY_CHECK: list[tuple[str, str]] = [
    ("RETRIEVAL_MODE:", ""),
    ("RETREIVAL_MODE:", ""),
    ("USER_INTENT:", ""),
    ("OUTPUT_CONTRACT:", ""),
    ("FORMAT_OVERRIDE:", ""),
    ("TURN_TYPE:", ""),
    ("REFRAME BRIEF", ""),
    ("FOLLOW-UP BRIEF", ""),
    ("Focused Mode – RETRIEVAL_MODE", ""),
    ("Conversational Mode – RETRIEVAL_MODE", ""),
    ("(MODE 1", "("),
    ("(MODE 2", "("),
    ("(MODE 3", "("),
    ("PRIOR CONTEXT:", ""),
    ("DO NOT REPEAT:", ""),
    ("[Not in retrieved sources; illustrative]", ""),
    ("[Not in retrieved sources]", ""),
    ("Query Type (Select one)", ""),
    ("[ ] Definitional", ""),
    ("**Answer Verification Notes**", ""),
    ("**Confidence gap**:", ""),
]

# Group 15 — internal QA/self-review commentary (never user-facing).
# Matches the appended "Answer Verification Notes" block and stray line-level
# confidence commentary about the answer's own hedging quality.
_INTERNAL_QA_BLOCK_RE = re.compile(
    r"(?:^-{3,}[ \t]*\n+)?"
    r"^\*\*Answer Verification Notes\*\*[ \t]*\n+"
    r"(?:^(?:>[ \t]*)?-[ \t].*(?:\n|\Z))*",
    re.MULTILINE,
)
_INTERNAL_QA_LINE_RE = re.compile(
    r"^.*(?:\*\*Confidence gap\*\*\s*:"
    r"|Confidence gap:"
    r"|uncertainty language used despite \d+ fetched"
    r"|Review the cited sources? directly to form a definitive conclusion).*$\n?",
    re.IGNORECASE | re.MULTILINE,
)

_TOA_SECTION_RE = re.compile(
    r"\n#{1,3}\s*Table of Authorities\s*[\s\S]*$"
    r"|\nTable of Authorities\s*[\s\S]*$"
    r"|\n### Sources\s*[\s\S]*$",
    re.IGNORECASE,
)

# Inline markdown citations produced by linkify_citations — shield before URL-stripping.
_MARKDOWN_LINK_RE = re.compile(
    r"\[([^\]]{1,240})\]\((https?://[^)\s]+(?:\s+\"[^\"]*\")?)\)"
)
_LINK_PLACEHOLDER_RE = re.compile(r"\x00MDLINK:(\d+)\x00")


def _shield_markdown_links(text: str) -> tuple[str, list[str]]:
    """Replace [label](url) spans with placeholders so URL-stripping regexes skip them."""
    links: list[str] = []

    def _repl(match: re.Match[str]) -> str:
        links.append(match.group(0))
        return f"\x00MDLINK:{len(links) - 1}\x00"

    return _MARKDOWN_LINK_RE.sub(_repl, text), links


def _restore_markdown_links(text: str, links: list[str]) -> str:
    """Restore placeholders from _shield_markdown_links."""
    if not links:
        return text

    def _repl(match: re.Match[str]) -> str:
        idx = int(match.group(1))
        return links[idx] if 0 <= idx < len(links) else match.group(0)

    return _LINK_PLACEHOLDER_RE.sub(_repl, text)


def _split_body_and_footer(text: str) -> tuple[str, str]:
    """Split prose body from ToA / Sources footer when present."""
    toa_match = _TOA_SECTION_RE.search(text)
    if toa_match:
        return text[: toa_match.start()], text[toa_match.start() :]
    return text, ""


def _strip_inline_urls_from_prose(text: str) -> str:
    """Remove raw URLs from prose but preserve URLs inside ToA / Sources footer."""
    if not text:
        return text
    body, footer = _split_body_and_footer(text)
    body, links = _shield_markdown_links(body)
    body = _INLINE_URL_RE.sub("", body)
    body = _restore_markdown_links(body, links)
    return body + footer


def is_infrastructure_error(text: str) -> bool:
    """Return True when *text* looks like a leaked internal error, not legal content."""
    if not text:
        return False
    return bool(_RAW_ERROR_RE.search(text) or _INFRA_ERROR_RE.search(text))


def remove_fabricated_citations(text: str) -> str:
    """Strip pattern-identified fabricated case citations from prose (not ToA footer)."""
    if not text:
        return text
    body, footer = _split_body_and_footer(text)
    body = _SELF_LABEL_TAG_RE.sub("", body)
    body = _FABRICATED_CASE_RE.sub("", body)
    body = _GENERIC_NCDRC_CONSUMER_RE.sub("", body)
    # Tidy gaps left by the strips — spaces/tabs only, so paragraph breaks
    # (\n\n) and markdown structure survive sanitization.
    body = re.sub(r"[ \t]{2,}", " ", body)
    body = re.sub(r"[ \t]+\n", "\n", body)
    return body + footer


# DPDP Act — fabricated section references (not in the Act)
_FABRICATED_DPDP_SECTIONS = (
    (re.compile(r"Section\s+8\s*\(\s*8\s*\)", re.IGNORECASE), "Section 8 (general obligations)"),
    (re.compile(r"Section\s+8\s*\(\s*9\s*\)", re.IGNORECASE), "Section 8 (general obligations)"),
    (re.compile(r"§\s*8\s*\(\s*9\s*\)", re.IGNORECASE), "Section 8 (general obligations)"),
    (re.compile(r"Section\s+16\s*\(\s*3\s*\+?\s*\)", re.IGNORECASE), "Section 16"),
    (
        re.compile(
            r"Section\s+25\b[^.\n]{0,80}(?:penalt|fine|crore|lakh)",
            re.IGNORECASE,
        ),
        "the DPDP Act penalty schedule",
    ),
    (
        re.compile(
            r"Section\s+28\b[^.\n]{0,80}(?:penalt|fine|crore|lakh)",
            re.IGNORECASE,
        ),
        "the DPDP Act penalty schedule",
    ),
)

_INBOUND_ODI_RE = re.compile(
    r"(inbound|foreign direct investment|fdi|equity issuance|fresh issue|"
    r"foreign collaboration)[^.]{0,120}\bForm\s+ODI\b",
    re.IGNORECASE,
)
_CURRENT_ARF_RE = re.compile(
    r"\bForm\s+ARF\b(?![^.]{0,40}(?:discontinu|abolish|replac))",
    re.IGNORECASE,
)


def block_fabricated_dpdp_sections(text: str) -> str:
    """Replace known fabricated DPDP section references with safe alternatives."""
    if not text:
        return text
    body, footer = _split_body_and_footer(text)
    for pattern, replacement in _FABRICATED_DPDP_SECTIONS:
        body = pattern.sub(replacement, body)
    return body + footer


def guard_fema_reporting_forms(text: str) -> str:
    """Correct clearly wrong inbound FDI form references."""
    if not text:
        return text

    def _fix_inbound_odi(match: re.Match[str]) -> str:
        return (
            match.group(0).replace("Form ODI", "Form FC-GPR")
            + " [Note: ODI is for outbound investment; inbound fresh issuance uses FC-GPR.]"
        )

    body, footer = _split_body_and_footer(text)
    body = _INBOUND_ODI_RE.sub(_fix_inbound_odi, body)
    body = _CURRENT_ARF_RE.sub(
        "Form ARF (discontinued — use FC-GPR/FC-TRS per current RBI master directions)",
        body,
    )
    return body + footer


def sanitize_output(text: str) -> str:
    """Apply all output sanitization pattern groups before user delivery."""
    if not text:
        return text

    if _RAW_ERROR_RE.search(text):
        logger.warning("sanitize_output: raw infrastructure error detected — replacing output")
        return GRACEFUL_ERROR_MESSAGE

    original = text
    body, footer = _split_body_and_footer(text)

    # HTML / scraper artifacts (legacy _sanitize_response behaviour) — prose only.
    # Shield linkified citations before breadcrumb stripping (it matches domains inside
    # markdown link destinations and would leave broken "[eSCR:4](https://" links).
    body, md_links = _shield_markdown_links(body)
    body = _SPAN_TAG_RE.sub(r"\1", body)
    body = _HTML_TAG_RE.sub("", body)
    body = _SCRAPER_META_RE.sub("", body)
    body = _URL_BREADCRUMB_RE.sub("", body)
    for bad, good in _MOJIBAKE_MAP:
        body = body.replace(bad, good)
    body = _restore_markdown_links(body, md_links)
    text = body + footer

    # Group 1 — routing metadata (full text; metadata should not appear in ToA)
    text = _ROUTING_LINE_RE.sub("", text)
    text = _RETRIEVAL_MODE_HEADING_RE.sub("", text)
    text = _RETRIEVAL_MODE_INLINE_RE.sub("", text)
    text = _TURN_TYPE_INLINE_RE.sub("", text)

    # Group 2 — fetch metadata
    text = _SNIPPET_UNVERIFIED_RE.sub("", text)
    body, footer = _split_body_and_footer(text)
    body = _FETCHED_TAG_RE.sub("", body)
    text = body + footer
    text = _strip_inline_urls_from_prose(text)

    # Group 3 — broken refs + empty/truncated links + HTML entities (prose only)
    body, footer = _split_body_and_footer(text)
    body = _EMPTY_LINK_RE.sub(r"\1", body)
    body = _TRUNCATED_SCHEME_RE.sub(r"\1", body)
    body = _BROKEN_URL_RE.sub("", body)
    body = _TRUNCATED_URL_RE.sub("", body)
    text = html.unescape(body + footer)
    text = _GARBLED_DEVANAGARI_RE.sub("", text)

    # Group 5-8 — heading annotations, risk/status tags, placeholders, privilege labels
    # Applied to prose body only so ToA footer links are not damaged.
    body, footer = _split_body_and_footer(text)
    body = _HEADING_MODE_RE.sub("", body)
    body = _RISK_TAG_RE.sub("", body)
    body = _PLACEHOLDER_ARTIFACT_RE.sub("", body)
    body = _PRIVILEGE_LINE_RE.sub("", body)
    body = _PRIVILEGE_INLINE_RE.sub("", body)
    text = body + footer

    # Group 9 — abort early if system prompt template structure leaked into body
    body, footer = _split_body_and_footer(text)
    if _SYSTEM_TEMPLATE_RE.search(body):
        logger.warning("sanitize_output: system prompt template detected in response — suppressing")
        return (
            "I'm not sure what you're looking for — could you rephrase your legal question? "
            "I'm here to help with Indian legal research."
        )

    # Group 10 — technical infrastructure strings (applied to full output as safety net)
    if _INFRA_ERROR_RE.search(text):
        text = _INFRA_ERROR_RE.sub(_INFRA_ERROR_REPLACEMENT, text)

    # Group 11 — self-labeled fabricated citations (prose body only)
    body, footer = _split_body_and_footer(text)
    if _SELF_LABELED_FABRICATION_RE.search(body):
        logger.warning("sanitize_output: self-labeled fabrication found — stripping")
        body = _SELF_LABELED_FABRICATION_RE.sub("", body)
    text = body + footer

    # Group 13 — pattern-identified fabricated case names (prose body only)
    text = remove_fabricated_citations(text)

    # DPDP fabricated-section hard block
    text = block_fabricated_dpdp_sections(text)

    # FEMA/FDI reporting form guard
    text = guard_fema_reporting_forms(text)

    # Numbered-list blank/placeholder strip and renumber (authoritative final pass)
    text = strip_blank_list_items(text)

    # Group 14 — garbled search-URL fragments (prose body only; ToA footer untouched)
    body, footer = _split_body_and_footer(text)
    if _GARBLED_URL_FRAGMENT_RE.search(body):
        logger.warning("sanitize_output: garbled URL fragment found — removing")
        body = _GARBLED_URL_FRAGMENT_RE.sub(_GARBLED_URL_REPLACEMENT, body)
    text = body + footer

    # Group 12 — suspicious circular numbers: flag inline for verification
    # (may be legitimate, so never stripped; skip if already flagged)
    if _SUSPICIOUS_CIRCULAR_RE.search(text):
        logger.warning(
            "sanitize_output: suspicious circular number pattern found — flagging for verification"
        )
        if _CIRCULAR_VERIFY_FLAG.strip() not in text:
            text = _SUSPICIOUS_CIRCULAR_RE.sub(
                lambda m: m.group(0) + _CIRCULAR_VERIFY_FLAG, text
            )

    # Platform names in bare prose (log only — legitimate in bracket citations and ToA)
    body, _footer = _split_body_and_footer(text)
    platform_hits = _PLATFORM_IN_PROSE_RE.findall(body)
    if platform_hits:
        logger.warning(
            "sanitize_output: platform name in prose (not a legal authority): %s",
            platform_hits[:3],
        )

    # Group 15 — internal QA/self-review commentary (defense-in-depth; the
    # in-code generator was removed, but this must never reach users if any
    # path reintroduces it). Applied to full text — the block was historically
    # appended after the Sources footer.
    if _INTERNAL_QA_BLOCK_RE.search(text) or _INTERNAL_QA_LINE_RE.search(text):
        logger.warning("sanitize_output: internal QA commentary leaked to output — stripping")
        text = _INTERNAL_QA_BLOCK_RE.sub("", text)
        text = _INTERNAL_QA_LINE_RE.sub("", text)

    # Group 17 — retrieval-budget / redaction artifacts (internal fetch-limit notes)
    if _RETRIEVAL_BUDGET_ARTIFACT_RE.search(text) or _RETRIEVAL_BUDGET_PHRASE_RE.search(text):
        logger.warning("sanitize_output: retrieval-budget artifact leaked to output — stripping")
        text = _RETRIEVAL_BUDGET_ARTIFACT_RE.sub("", text)
        text = _RETRIEVAL_BUDGET_PHRASE_RE.sub("", text)

    # Group 16 — LLM debug / internal markers
    if _INVALID_SOURCE_TAG_RE.search(text):
        logger.warning("sanitize_output: INVALID SOURCE DETECTED tag leaked — stripping")
        text = _INVALID_SOURCE_TAG_RE.sub("", text)
    if _END_OF_RESPONSE_RE.search(text):
        logger.warning("sanitize_output: End of Response marker leaked — stripping")
        text = _END_OF_RESPONSE_RE.sub("", text)
    text = _TRAILING_HASH_JUNK_RE.sub("", text)
    text = _GARBLED_LLM_ARTIFACT_RE.sub("", text)
    text = _DEBUG_ALLCAPS_BRACKET_RE.sub("", text)

    # Secondary assertion sweep — catch any metadata that slipped through pattern groups
    for _pat, _rep in _METADATA_SECONDARY_CHECK:
        if _pat in text:
            logger.warning(
                "sanitize_output: secondary sweep caught leaked metadata: %r", _pat
            )
            text = text.replace(_pat, _rep)

    # Cleanup blank lines left by removals
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = re.sub(r"(?<=[^\n])[ \t]{3,}", "  ", text)
    text = text.strip()

    if text != original:
        logger.debug("sanitize_output stripped internal metadata/artifacts from response")

    return text
