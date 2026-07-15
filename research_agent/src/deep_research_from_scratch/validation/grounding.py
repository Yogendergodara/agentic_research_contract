"""Report grounding and delivery gate.

Prevents the final memo from containing:
- Ratios or holdings for cases whose source documents were not retrieved
- Citation tokens that reference out-of-range source indices
- Database platform names leaked into prose
- Truncated (mid-sentence) sections

All public functions take a plain string report and an optional list of
RetrievedSource objects. They return a modified report string and/or a
structured issues object.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from deep_research_from_scratch.source_registry import RetrievedSource

# Back-reference patterns: [Indian Kanoon:3], [India Code:2], [Source 1], etc.
_BACKREF_RE = re.compile(
    r"\[(?:Indian Kanoon|India Code|IndiaCode|digiscr|ibclaw|web)[:\s]+(\d+)\]",
    re.IGNORECASE,
)

# Ratio / key-holding line patterns
_RATIO_LINE_RE = re.compile(
    r"^\s*(Ratio|Key [Hh]olding)\s*[:\-–]",
    re.MULTILINE,
)

# Case block: a list entry (- or numbered) followed by ratio/holding lines
# Matches: "- Case v. Party [ref]\n  Ratio: ..." up to the next blank line or "-"
_CASE_BLOCK_RE = re.compile(
    r"(?m)^[ \t]*[-\*]\s+.+?\[(?:CITATION REMOVED[^\]]*)\][^\n]*\n"
    r"(?:[ \t]+(?:Ratio|Key [Hh]olding)[^\n]*\n)*",
)

# Reporter citation pattern (e.g. "1964 SCR (5) 344", "(2020) 8 SCC 1")
_REPORTER_RE = re.compile(
    r"\(\d{4}\)\s+\d+\s+SCC\s+\d+|"
    r"\d{4}\s+SCR\s+\(\d+\)\s+\d+|"
    r"AIR\s+\d{4}\s+SC\s+\d+|"
    r"\d{4}\s+\(\d+\)\s+SCC\s+\d+",
    re.IGNORECASE,
)

# Database name leakage in prose
_DB_NAMES_RE = re.compile(
    r"\b(Indian Kanoon|India Code|IndiaCode|digiscr\.sci\.gov\.in|ibclaw\.in|"
    r"indiankanoon\.org)\b(?!\])",
    re.IGNORECASE,
)

# Sentence that ends without terminal punctuation (truncation signal)
_INCOMPLETE_SENTENCE_RE = re.compile(r"[a-zA-Z0-9,\"\']$", re.MULTILINE)


@dataclass
class GroundingIssues:
    ungrounded_ratios: list[str] = field(default_factory=list)
    out_of_range_citations: list[int] = field(default_factory=list)
    fabricated_reporters: list[str] = field(default_factory=list)
    truncated: bool = False


def cited_source_indices(report: str) -> set[int]:
    """Return the set of 1-based source indices cited anywhere in the report."""
    return {int(m.group(1)) for m in _BACKREF_RE.finditer(report)}


def verify_ratio_grounding(
    report: str,
    sources: list[RetrievedSource],
) -> list[str]:
    """Return ratio text snippets that have no grounding in any source excerpt.

    A ratio is considered grounded if at least one word of its text appears
    verbatim (case-insensitive) in any fetched source's excerpt.
    """
    corpus = " ".join(
        (s.excerpt or "") for s in sources if s.fetched
    ).lower()

    ungrounded: list[str] = []
    for match in _RATIO_LINE_RE.finditer(report):
        # Grab the rest of the line
        line_start = match.end()
        line_end = report.find("\n", line_start)
        ratio_text = report[line_start: line_end if line_end != -1 else None].strip().strip('"')
        if not ratio_text:
            continue
        # Grounded if 3+ consecutive words appear in the corpus
        words = ratio_text.lower().split()
        found = False
        for i in range(len(words) - 2):
            phrase = " ".join(words[i:i+3])
            if phrase in corpus:
                found = True
                break
        if not found:
            ungrounded.append(ratio_text)
    return ungrounded


def redact_out_of_range_citations(
    report: str,
    sources: list[RetrievedSource],
) -> str:
    """Replace [Label:N] back-references where N > len(sources) with [CITATION REMOVED]."""
    n = len(sources)

    def _redact(match: re.Match) -> str:
        idx = int(match.group(1))
        if idx > n:
            return "[CITATION REMOVED — source index out of range]"
        return match.group(0)

    return _BACKREF_RE.sub(_redact, report)


def strip_ungrounded_case_blocks(report: str) -> str:
    """Remove list-item case blocks that are already marked [CITATION REMOVED].

    Leaves the rest of the report intact.
    """
    return _CASE_BLOCK_RE.sub("", report)


def _redact_ratio_lines(report: str, ungrounded: list[str]) -> str:
    """Replace ungrounded ratio/holding lines with a [RATIO NOT SUPPORTED] marker."""
    if not ungrounded:
        return report

    ungrounded_lower = {u.lower() for u in ungrounded}

    def _replace_line(match: re.Match) -> str:
        line_start = match.end()
        line_end = report.find("\n", line_start)
        ratio_text = report[line_start: line_end if line_end != -1 else None].strip().strip('"')
        if ratio_text.lower() in ungrounded_lower:
            return match.group(0)[:match.end() - match.start()] + \
                "[RATIO NOT SUPPORTED BY RETRIEVED TEXT — omitted]\n"
        return match.group(0)

    lines = report.splitlines(keepends=True)
    result: list[str] = []
    for line in lines:
        if _RATIO_LINE_RE.match(line):
            ratio_text = line.split(":", 1)[-1].strip().strip('"')
            if ratio_text.lower() in ungrounded_lower:
                line = re.sub(r"(Ratio|Key [Hh]olding)\s*[:\-–].*",
                              r"\1: [RATIO NOT SUPPORTED BY RETRIEVED TEXT]", line)
        result.append(line)
    return "".join(result)


def fix_leaked_database_citations(text: str) -> str:
    """Remove database platform names used as if they were legal authorities in prose."""
    return _DB_NAMES_RE.sub("", text).strip()


def detect_truncation(report: str) -> bool:
    """Return True if the report appears to have a mid-sentence cut.

    Checks both the final line and any paragraph (non-empty line followed by a
    blank line) that ends without terminal punctuation.
    """
    if not report:
        return False

    # Check last non-empty line
    stripped = report.rstrip()
    last_line = stripped.splitlines()[-1].strip()
    last_ends_incomplete = bool(re.search(r"[a-zA-Z0-9,\"\':]$", last_line)) and \
        not re.search(r"[.!?*\)\"\'\`]$", last_line)

    # Check paragraph endings: a content line followed by a blank line that
    # ends without terminal punctuation suggests a truncated sentence.
    lines = report.splitlines()
    for i, line in enumerate(lines):
        content = line.strip()
        if not content:
            continue
        # Is this line followed by a blank line (paragraph break)?
        next_blank = (i + 1 < len(lines) and not lines[i + 1].strip())
        if not next_blank:
            continue
        # Ignore section headings
        if content.startswith("#"):
            continue
        # If the content line ends with a word/number but no punctuation → truncated
        if re.search(r"[a-zA-Z0-9]$", content) and not re.search(r"[.!?*\)\"\'\`:\-]$", content):
            return True

    return last_ends_incomplete


def build_cited_authorities_section(
    report: str,
    sources: list[RetrievedSource],
) -> str:
    """Build (or rebuild) a Table of Authorities listing only cited sources.

    Sources not referenced anywhere in the report body are excluded.
    """
    cited = cited_source_indices(report)
    if not cited:
        return report

    rows: list[str] = []
    for i, source in enumerate(sources, start=1):
        if i not in cited:
            continue
        url = source.url or ""
        title = source.title or f"Source {i}"
        label = f"[Source {i}]"
        if url:
            entry = f"{label} [{title}]({url})"
        else:
            entry = f"{label} {title}"
        if source.citation:
            entry += f" — {source.citation}"
        rows.append(entry)

    if not rows:
        return report

    # Remove existing authorities block
    cleaned = re.sub(
        r"\n## Table of Authorities[\s\S]*?(?=\n## |\Z)",
        "",
        report,
        flags=re.IGNORECASE,
    )
    return cleaned.rstrip() + "\n\n## Table of Authorities\n\n" + "\n".join(rows)


def apply_delivery_grounding_gate(
    report: str,
    sources: list[RetrievedSource],
    findings: str = "",
    fabricated: list[str] | None = None,
) -> tuple[str, GroundingIssues]:
    """Apply all grounding checks and return a cleaned report + issues summary.

    Steps:
    1. Verify ratio grounding against source excerpts
    2. Redact ungrounded ratio lines
    3. Strip case blocks for [CITATION REMOVED] entries
    4. Redact out-of-range citation tokens
    5. Remove fabricated reporter citations (if provided)
    6. Remove entire case blocks for sources not in the source list
    7. Fix leaked database names
    8. Detect truncation

    The returned report has all issues redacted inline.
    """
    issues = GroundingIssues()

    # 1 & 2: ratio grounding
    ungrounded = verify_ratio_grounding(report, sources)
    issues.ungrounded_ratios = ungrounded
    report = _redact_ratio_lines(report, ungrounded)

    # 3: out-of-range citations (must run BEFORE strip so CITATION REMOVED markers are present)
    n = len(sources)
    out_of_range = [int(m.group(1)) for m in _BACKREF_RE.finditer(report) if int(m.group(1)) > n]
    issues.out_of_range_citations = list(set(out_of_range))
    report = redact_out_of_range_citations(report, sources)

    # 4: strip citation-removed case blocks (now that CITATION REMOVED tokens are in place)
    report = strip_ungrounded_case_blocks(report)

    # 5: fabricated reporter citations
    if fabricated:
        for reporter in fabricated:
            if reporter in report:
                report = report.replace(reporter, f"[CITATION REMOVED — {reporter}]")
                issues.fabricated_reporters.append(reporter)

    # 6: remove entire case blocks for unretrieved source indices
    source_urls = {s.url for s in sources if s.url}
    source_titles = {(s.title or "").lower() for s in sources}

    # Find case names in report that don't match any source title
    case_name_re = re.compile(r"[-\*]\s+([A-Z][a-zA-Z0-9\s\.\(\)&]+v\.?\s+[A-Z][a-zA-Z0-9\s\.\(\)&]+?)\s+\[")
    for match in list(case_name_re.finditer(report)):
        case_name = match.group(1).strip()
        if not any(case_name.lower() in t for t in source_titles):
            # Remove the entire bullet entry (case name + any following ratio/holding lines)
            pattern = re.compile(
                re.escape(f"- {case_name}") + r"[^\n]*\n(?:[ \t]+(?:Ratio|Key [Hh]olding)[^\n]*\n)*",
                re.IGNORECASE,
            )
            report = pattern.sub("", report)

    # 7: fix leaked database names
    report = fix_leaked_database_citations(report)

    # 8: truncation
    issues.truncated = detect_truncation(report)

    return report, issues
