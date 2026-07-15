"""Court-level consistency checker.

Detects when a report places a case under the wrong court heading — e.g. citing
a High Court case under a "Supreme Court Precedents" heading. Also surfaces SC
authority embedded inside HC excerpts so the writer can cite them directly.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from deep_research_from_scratch.source_registry import RetrievedSource

# Patterns that identify Supreme Court citations inside source text
_SC_CITATION_RE = re.compile(
    r"(?:AIR\s+\d{4}\s+SC\s+\d+|"
    r"\(\d{4}\)\s+\d+\s+SCC\s+\d+|"
    r"Civil Appeal No\.?\s*\d+/\d{4}\s*\(SC\)|"
    r"\b(?:Supreme Court|the Apex Court)\b)",
    re.IGNORECASE,
)

# Source title → court level heuristics
_COURT_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    # Supreme Court — match "SC" only when surrounded by non-alphanumeric (AIR 2001 SC 123)
    (re.compile(r"Supreme Court|Apex Court|\bSC\s+\d|\bSCC\s+\d|\bSCR\s+\(", re.IGNORECASE), "Supreme Court"),
    # High Courts — full name, known HC abbreviations in AIR citations (All, Bom, Cal, Del, Mad, etc.)
    (re.compile(
        r"High Court|\bHC\b|Allahabad|Bombay|Calcutta|Delhi|Madras|Kerala|Karnataka|"
        r"Gujarat|Rajasthan|Punjab|Haryana|Himachal|Orissa|Patna|Gauhati|Jharkhand|"
        r"Chhattisgarh|Telangana|Andhra|Uttarakhand|Madhya Pradesh|"
        r"\bAIR\s+\d{4}\s+(?:All|Bom|Cal|Del|Mad|Ker|Kar|Guj|Raj|Pat|Ori|HP|M\.P\.|"
        r"Gau|Jhar|Chh|AP|MP)\b",
        re.IGNORECASE,
    ), "High Court"),
    (re.compile(r"\b(District Court|Sessions Court|CJM|JMFC|Magistrate|NCLT|NCLAT|SAT|TDSAT|ITAT|Tribunal)\b", re.IGNORECASE), "Lower Court / Tribunal"),
]

# Report section headings that imply a specific court
_HEADING_COURT_MAP: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"Supreme Court Precedents?|SC (Rulings?|Judgments?|Cases?|Decisions?)", re.IGNORECASE), "Supreme Court"),
    (re.compile(r"High Court (Decisions?|Rulings?|Judgments?|Cases?)", re.IGNORECASE), "High Court"),
    (re.compile(r"(Tribunal|NCLT|NCLAT) (Decisions?|Orders?)", re.IGNORECASE), "Lower Court / Tribunal"),
]

# Matches citation back-references like [Indian Kanoon:2] or [Source 3]
_BACKREF_RE = re.compile(r"\[(?:Indian Kanoon|Source|Ref|Doc)[:\s]+(\d+)\]", re.IGNORECASE)


@dataclass
class CourtContradiction:
    source_index: int
    source_title: str
    stated_court: str
    derived_court: str


def _derive_court(source: RetrievedSource) -> str | None:
    """Infer court level from source title and citation metadata."""
    text = f"{source.title or ''} {source.citation or ''}"
    for pattern, level in _COURT_PATTERNS:
        if pattern.search(text):
            return level
    return None


def court_level_by_index(sources: list[RetrievedSource]) -> dict[int, str]:
    """Return {1-based-index: court_level} for each source where derivable."""
    result: dict[int, str] = {}
    for i, source in enumerate(sources, start=1):
        level = _derive_court(source)
        if level:
            result[i] = level
    return result


def _current_section_court(line: str) -> str | None:
    for pattern, court in _HEADING_COURT_MAP:
        if pattern.search(line):
            return court
    return None


def detect_court_contradictions(
    report: str,
    sources: list[RetrievedSource],
) -> list[CourtContradiction]:
    """Find cases placed under the wrong court-level section heading."""
    level_map = court_level_by_index(sources)
    contradictions: list[CourtContradiction] = []
    current_heading_court: str | None = None

    for line in report.splitlines():
        # Update heading context on section lines
        if line.startswith("#"):
            current_heading_court = _current_section_court(line)
            continue

        if current_heading_court is None:
            continue

        # Find any back-references in this line
        for match in _BACKREF_RE.finditer(line):
            idx = int(match.group(1))
            if idx not in level_map:
                continue
            derived = level_map[idx]
            if derived != current_heading_court:
                source = sources[idx - 1]
                contradictions.append(
                    CourtContradiction(
                        source_index=idx,
                        source_title=source.title or f"Source {idx}",
                        stated_court=current_heading_court,
                        derived_court=derived,
                    )
                )

    return contradictions


def annotate_court_levels(
    report: str,
    sources: list[RetrievedSource],
) -> str:
    """Append inline court-level correction markers where contradictions exist."""
    contradictions = detect_court_contradictions(report, sources)
    if not contradictions:
        return report

    # Build a lookup: source_index → derived_court
    correction_map = {c.source_index: c.derived_court for c in contradictions}

    lines: list[str] = []
    for line in report.splitlines():
        for match in _BACKREF_RE.finditer(line):
            idx = int(match.group(1))
            if idx in correction_map:
                line = line + f"  [Court level per source record: {correction_map[idx]}]"
                break
        lines.append(line)

    return "\n".join(lines)


def embedded_higher_authorities(
    sources: list[RetrievedSource],
) -> list[str]:
    """Extract SC citations embedded inside lower-court source excerpts.

    Useful for surfacing authoritative precedents that the writer can cite
    directly rather than through the lower-court discussion of them.
    """
    found: list[str] = []
    for source in sources:
        derived = _derive_court(source)
        if derived == "Supreme Court":
            continue
        excerpt = source.excerpt or ""
        for match in _SC_CITATION_RE.finditer(excerpt):
            citation = match.group(0)
            if citation not in found:
                found.append(citation)
    return found
