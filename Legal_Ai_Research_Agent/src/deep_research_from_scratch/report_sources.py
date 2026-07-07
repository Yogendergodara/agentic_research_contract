"""Post-processing helpers to ensure citation quality in delivered memoranda."""

from __future__ import annotations

import re

from deep_research_from_scratch.domain_policy import is_table_of_authorities_exclusion
from deep_research_from_scratch.source_registry import (
    RetrievedSource,
    citation_label,
    classify_authority_tier,
    filter_citable_sources,
)

_TIMELINE_MARKERS = (
    ("incident", ("incident", "occurrence", "accident", "offence", "offense", "crash")),
    ("fir", ("fir", "first information report", "complaint registered")),
    ("arrest", ("arrest", "taken into custody", "custody")),
    ("bail", ("bail", "anticipatory bail", "interim bail")),
    ("chargesheet", ("chargesheet", "charge sheet", "charge-sheet", "final report")),
    ("trial", ("trial", "sessions court", "framing of charge", "charge framed")),
    ("appeal", ("appeal", "revision", "writ petition", "special leave")),
)


def build_source_index_map(sources: list[RetrievedSource]) -> dict[int, RetrievedSource]:
    citable = filter_citable_sources(sources)
    return {index: src for index, src in enumerate(citable, 1)}


_AUTHORITY_TIER_LABEL: dict[str, str] = {
    "primary": "Primary authority",
    "secondary": "Secondary source",
    "unknown": "Source",
}

# Inline status / confidence tags the writer may emit — stripped before delivery.
_STATUS_TAG_RE = re.compile(
    r"\*{0,2}\s*\[\s*"
    r"(?:VERIFIED|UNVERIFIED|SNIPPET(?:\s+ONLY)?|FETCHED|WRONG\s+CASE|ACCESS\s+DENIED|"
    r"ESTABLISHED|LIKELY|UNCERTAIN|NOT\s+FOUND|fetched|snippet\s+only|access\s+denied)"
    r"(?::[^\]]*)?\s*\]\*{0,2}[ \t]*",
    re.IGNORECASE,
)

_CITATION_LABEL_RE = re.compile(
    r"\[(?:(?:Indian Kanoon|India Code|eSCR|Semantic|web)|[A-Za-z][A-Za-z\s]*):\d+\]",
    re.IGNORECASE,
)

_FOREIGN_AUTHORITY_MARKERS = re.compile(
    r"\b(?:UKHL|UKSC|USSC|EWCA|EWHC|House of Lords)\b",
    re.IGNORECASE,
)


def strip_status_tags(text: str) -> str:
    """Remove inline status/confidence tags from user-facing report text."""
    if not text:
        return text

    result_lines: list[str] = []
    for line in text.splitlines():
        cleaned = _STATUS_TAG_RE.sub("", line)
        cleaned = re.sub(r"^(\s*)[—–:]\s+", r"\1", cleaned)
        cleaned = re.sub(r"[ \t]{2,}", " ", cleaned)
        result_lines.append(cleaned)
    return "\n".join(result_lines)


def _keep_in_key_authorities(src: RetrievedSource) -> bool:
    """Return False for foreign or jurisdictionally irrelevant Key Authorities rows."""
    stype = (src.source_type or "web").lower()
    if stype in {"indiankanoon", "indiacode", "escr"}:
        return True

    if classify_authority_tier(src.url or "") == "primary":
        return True

    title = src.title or ""
    if _FOREIGN_AUTHORITY_MARKERS.search(title):
        return False

    return stype != "web"


def format_key_authorities(report: str, sources: list[RetrievedSource]) -> str:
    """Rewrite Key Authorities entries with descriptive links; drop foreign sources."""
    if not report:
        return report

    label_map = {citation_label(src, index): src for index, src in enumerate(sources, 1)}
    result_lines: list[str] = []
    in_section = False

    for line in report.splitlines():
        stripped = line.strip()
        if re.match(r"^##\s+Key Authorities\s*$", stripped, re.IGNORECASE):
            in_section = True
            result_lines.append(line)
            continue
        if in_section and re.match(r"^##\s+\S", stripped):
            in_section = False

        if not in_section:
            result_lines.append(line)
            continue

        token_match = _CITATION_LABEL_RE.search(line)
        if token_match is None:
            result_lines.append(line)
            continue

        token = token_match.group(0)
        src = label_map.get(token)
        if src is None or not _keep_in_key_authorities(src):
            continue

        url = (src.url or "").strip()
        title = (src.title or "Source").strip()
        if url.startswith("http") and f"[{title}](" not in line:
            link = f"[{title}]({url})"
            result_lines.append(line.replace(token, f"{token} {link}", 1))
        else:
            result_lines.append(line)

    return "\n".join(result_lines)


def linkify_citations(report: str, sources: list[RetrievedSource]) -> str:
    """Replace inline [Label:n] tokens with markdown links [Label:n](url).

    Uses a two-tier lookup:
    1. Exact label match — [eSCR:1] → the source registered as eSCR index 1.
    2. Type-prefix fallback — [eSCR:10] (no exact match) → cycles through eSCR
       sources in order so different numbers map to different URLs rather than
       all resolving to the most-recently-fetched document.

    Lines inside the ``## Table of Authorities`` block are left unchanged because
    they already carry fully-formed markdown links.
    """
    if not report:
        return report

    citable = filter_citable_sources(sources)
    if not citable:
        return report

    # Primary lookup: exact label string → source (e.g. "[eSCR:1]" → src)
    exact_map: dict[str, RetrievedSource] = {
        citation_label(src, i): src for i, src in enumerate(citable, 1)
    }

    # Secondary lookup: type prefix → ordered list of sources of that type.
    # Lets [eSCR:10], [eSCR:12] each map to a *different* eSCR source rather
    # than both collapsing to the last-fetched one.
    from collections import defaultdict
    type_queues: dict[str, list[RetrievedSource]] = defaultdict(list)
    for src in citable:
        stype = (src.source_type or "web").lower()
        from deep_research_from_scratch.source_registry import _SOURCE_TYPE_LABELS
        prefix = _SOURCE_TYPE_LABELS.get(stype, stype.title())
        type_queues[prefix].append(src)
    type_cursors: dict[str, int] = {k: 0 for k in type_queues}

    _CITATION_RE = re.compile(r"\[((?:[A-Za-z][A-Za-z\s]*:\s*)?(\d+))\](?!\()")

    def _replace(match: re.Match[str]) -> str:
        inner = match.group(1)          # e.g. "eSCR:12" or "12"
        token = match.group(0)          # e.g. "[eSCR:12]"

        # Tier 1 — exact registry label
        src = exact_map.get(token)

        # Tier 2 — type-prefix round-robin
        if src is None:
            colon_idx = inner.rfind(":")
            if colon_idx != -1:
                prefix = inner[:colon_idx].strip()   # "eSCR"
                queue = type_queues.get(prefix, [])
                cursor = type_cursors.get(prefix, 0)
                if cursor < len(queue):
                    src = queue[cursor]
                    type_cursors[prefix] = cursor + 1

        if src is None:
            return token
        url = (src.url or "").strip()
        if not url.startswith("http"):
            return token
        return f"[{inner}]({url})"

    result_lines: list[str] = []
    in_authorities = False
    for line in report.splitlines():
        stripped = line.strip()
        if re.match(r"^##\s+Table of Authorities", stripped, re.IGNORECASE):
            in_authorities = True
            result_lines.append(line)
            continue
        if in_authorities and re.match(r"^##\s+\S", stripped) and not re.match(
            r"^##\s+Table of Authorities", stripped, re.IGNORECASE
        ):
            in_authorities = False
        result_lines.append(line if in_authorities else _CITATION_RE.sub(_replace, line))

    return "\n".join(result_lines)


def build_procedural_timeline_digest(
    sources: list[RetrievedSource],
    research_brief: str = "",
) -> str:
    """Surface procedural milestones from fetched excerpts for the writer."""
    fetched = [s for s in filter_citable_sources(sources) if s.fetched and s.excerpt]
    if not fetched:
        return (
            "(No procedural timeline hints — build Case Timeline from Findings; "
            "mark undocumented milestones as NOT FOUND in retrieved sources.)"
        )

    lines = [
        "## Procedural Timeline Hints — use in Case Timeline section",
        "Extract dates/events ONLY from the excerpts below. Do not invent dates.",
        "",
    ]
    for milestone, keywords in _TIMELINE_MARKERS:
        hits: list[str] = []
        for index, src in enumerate(fetched, 1):
            excerpt = (src.excerpt or "").lower()
            if any(keyword in excerpt for keyword in keywords):
                snippet = src.excerpt[:400].replace("\n", " ")
                hits.append(f"- [{index}] {src.title}: {snippet}")
        lines.append(f"### {milestone.title()}")
        if hits:
            lines.extend(hits[:3])
        else:
            lines.append("- Not documented in retrieved sources.")
        lines.append("")

    if research_brief.strip():
        lines.append(f"Brief context: {research_brief.strip()[:500]}")
    return "\n".join(lines).rstrip()


def build_case_digest(sources: list[RetrievedSource]) -> str:
    """Structured per-case digest so the writer analyzes every fetched judgment."""
    fetched = [
        s for s in filter_citable_sources(sources) if s.fetched and s.url
    ]
    if not fetched:
        return "(No case digest — no fetched primary sources. Do not invent holdings.)"

    lines = [
        "## Case Digest — analyze EACH fetched source below in Discussion",
        "Use the full URL exactly as shown. Do not truncate URLs.",
        "",
    ]
    for index, src in enumerate(fetched, 1):
        lines.append(f"### [{index}] {src.title}")
        lines.append(f"Full URL: {src.url}")
        lines.append(f"Status: FETCHED | Tier: {src.authority_tier}")
        if src.citation:
            lines.append(f"Citation: {src.citation}")
        if src.excerpt:
            lines.append(f"Key text from source:\n{src.excerpt[:1500]}")
        lines.append("")
    return "\n".join(lines).rstrip()


_SCRAPER_ARTIFACT_RE = re.compile(r"^[\s\*\-·•►▸▶▷◆◇○●\|]+")
_WHITESPACE_RE = re.compile(r"\s+")


_FOOTER_SECTION_RE = re.compile(
    r"\n## Table of Authorities\s*[\s\S]*$|\n### Sources\s*[\s\S]*$",
    re.IGNORECASE,
)

_INLINE_CITATION_RE = re.compile(r"\[(?:[A-Za-z][A-Za-z\s]*:\s*)?(\d+)\]")

_UNIVERSAL_TOA_URL_PATTERNS = (
    r"contact[-\s]?us",
    r"supremecourtofindia\.nic\.in/contact",
    r"sci\.gov\.in.*contact",
    r"\.gov\.uk/",
    r"supremecourt\.gov",
    r"law\.cornell\.edu",
    r"findlaw\.com",
)
_UNIVERSAL_TOA_URL_RE = re.compile("|".join(_UNIVERSAL_TOA_URL_PATTERNS), re.IGNORECASE)
_UNIVERSAL_TOA_TITLE_RE = re.compile(
    r"(contact\s+us|supreme\s+court\s+of\s+india\s*[-–]?\s*wikipedia)",
    re.IGNORECASE,
)


def cited_source_indices(body: str) -> set[int]:
    """Extract 1-based citation indices referenced in the answer body."""
    text = _FOOTER_SECTION_RE.sub("", body or "")
    return {int(m.group(1)) for m in _INLINE_CITATION_RE.finditer(text)}


def is_universal_toa_exclusion(src: RetrievedSource) -> bool:
    """Sources that must never appear in the Table of Authorities."""
    return is_table_of_authorities_exclusion(src.url or "", src.title or "")


def filter_toa_eligible_sources(
    report: str,
    sources: list[RetrievedSource],
) -> list[RetrievedSource]:
    """Return citable sources that are body-cited and not universally excluded."""
    cited = cited_source_indices(report)
    if not cited:
        return []
    citable = filter_citable_sources(sources)
    eligible: list[RetrievedSource] = []
    for index, src in enumerate(citable, 1):
        if index not in cited:
            continue
        if is_universal_toa_exclusion(src):
            continue
        if not (src.url or "").strip().startswith("http"):
            continue
        eligible.append(src)
    return eligible


def resolve_delivery_sources(state: dict) -> list[RetrievedSource]:
    """Return per-turn sources for delivery — never session-accumulated sources."""
    raw = state.get("turn_retrieved_sources") or []
    return [
        item if isinstance(item, RetrievedSource) else RetrievedSource(**item)
        for item in raw
    ]


def _clean_source_title(raw: str) -> str:
    """Strip leading scraper artifact characters and normalize whitespace."""
    title = _SCRAPER_ARTIFACT_RE.sub("", raw).strip()
    title = _WHITESPACE_RE.sub(" ", title)
    if len(title) > 120:
        title = title[:117] + "..."
    return title or "Source"


def ensure_sources_section(report: str, sources: list[RetrievedSource]) -> str:
    """Ensure ## Table of Authorities lists body-cited sources with clickable links.

    The positional index check (index in cited) can fail when the LLM uses its
    own accumulated citation counter rather than the source-registry positions.
    When no entries pass the check, fall back to listing ALL citable fetched
    sources so the ToA always shows real retrieved documents rather than
    preserving the LLM's potentially wrong-URL generated ToA.
    """
    cited = cited_source_indices(report or "")
    if not cited:
        return report

    citable = filter_citable_sources(sources)

    def _build_entry(index: int, src: RetrievedSource) -> str | None:
        if is_universal_toa_exclusion(src):
            return None
        url = (src.url or "").strip()
        if not url.startswith("http"):
            return None
        title = _clean_source_title(src.title or "Source")
        label = citation_label(src, index)
        entry = f"{label} [{title}]({url})"
        if src.citation:
            entry += f" — {src.citation}"
        return entry

    # First pass: only include sources whose position index appears in the body
    entries: list[str] = []
    for index, src in enumerate(citable, 1):
        if index not in cited:
            continue
        e = _build_entry(index, src)
        if e:
            entries.append(e)

    # Fallback: positional mismatch (LLM used its own numbering). Include all
    # fetched citable sources so the ToA is correct even when inline numbers
    # don't align with registry positions.
    if not entries:
        for index, src in enumerate(citable, 1):
            if not src.fetched:
                continue
            e = _build_entry(index, src)
            if e:
                entries.append(e)

    if not entries:
        # Strip any LLM-generated ToA and return without one rather than leaving
        # the wrong-URL version intact.
        text = report or ""
        text = re.sub(
            r"\n##?\s*Table of Authorities[\s\S]*?(?=\n## |\Z)",
            "",
            text,
            flags=re.IGNORECASE,
        )
        return text.rstrip()

    text = report or ""
    # Remove any LLM-generated Table of Authorities block (with or without ## prefix)
    text = re.sub(
        r"\n##?\s*Table of Authorities[\s\S]*?(?=\n## |\Z)",
        "",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(
        r"\n### Sources\s*[\s\S]*?(?=\n## |\Z)",
        "",
        text,
        flags=re.IGNORECASE,
    )
    # Also strip LLM-generated Statutes/Case Law/Web Sources category blocks
    text = re.sub(
        r"\n(?:Statutes|Case Law|Web Sources)\s*\n[\s\S]*?(?=\n(?:Statutes|Case Law|Web Sources|##)|\Z)",
        "",
        text,
        flags=re.IGNORECASE,
    )
    return text.rstrip() + "\n\n## Table of Authorities\n\n### Sources\n\n" + "\n".join(entries)
