"""Judicial Trend Analysis Engine — Problem 10.

Identifies patterns across retrieved judgments:
  - Supreme Court trend on an issue
  - High Court-specific trends (Delhi, Bombay, Calcutta, Madras, etc.)
  - Emerging / settled / conflicting positions
  - Court-level divergence

Output feeds the mandatory "Judicial Trends" section of the final memo.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from deep_research_from_scratch.source_registry import RetrievedSource


# ── Trend Direction ───────────────────────────────────────────────────────────

class TrendDirection(str, Enum):
    SETTLED = "Settled"          # Consistent line of authority
    EMERGING = "Emerging"        # Recent cases moving in a new direction
    CONFLICTING = "Conflicting"  # Courts differ; no clear resolution
    EVOLVING = "Evolving"        # Gradual shift in interpretation
    REVERSAL = "Reversal"        # Recent larger bench overruled earlier position
    INSUFFICIENT = "Insufficient data"  # Too few cases to identify a trend


# ── Data Models ───────────────────────────────────────────────────────────────

@dataclass
class CaseTrendPoint:
    """A single case data-point for trend analysis."""
    case_name: str
    court: str
    year: int
    url: str
    holding_snippet: str
    is_sc: bool = False
    hc_name: str = ""


@dataclass
class CourtTrend:
    """Trend for a specific court or court group."""
    court_group: str            # e.g. "Supreme Court of India", "Delhi High Court"
    direction: TrendDirection
    description: str            # 1-3 sentence narrative
    cases: list[CaseTrendPoint] = field(default_factory=list)
    year_range: tuple[int, int] | None = None
    diverges_from: str = ""     # court group this diverges from, if any


@dataclass
class TrendReport:
    """Complete trend analysis for all retrieved sources."""
    overall_direction: TrendDirection
    overall_description: str
    court_trends: list[CourtTrend] = field(default_factory=list)
    emerging_signals: list[str] = field(default_factory=list)
    unresolved_conflicts: list[str] = field(default_factory=list)
    recent_landmark: str = ""   # most recent significant case


# ── Extraction helpers ────────────────────────────────────────────────────────

_YEAR_PATTERN = re.compile(r"\b(19[5-9]\d|20[0-2]\d)\b")
_SC_SIGNALS = re.compile(
    r"\b(supreme court|SC\b|INSC\b|SCC\b|AIR\s*\d{4}\s*SC)\b",
    re.IGNORECASE,
)
_HC_NAMES = {
    "Delhi High Court": re.compile(r"\b(delhi\s+high\s*court|DHC|delhi\s+HC)\b", re.IGNORECASE),
    "Bombay High Court": re.compile(r"\b(bombay\s+high\s*court|BHC|mumbai\s+high\s*court)\b", re.IGNORECASE),
    "Calcutta High Court": re.compile(r"\b(calcutta\s+high\s*court|CHC)\b", re.IGNORECASE),
    "Madras High Court": re.compile(r"\b(madras\s+high\s*court|MHC)\b", re.IGNORECASE),
    "Allahabad High Court": re.compile(r"\b(allahabad\s+high\s*court|AHC)\b", re.IGNORECASE),
    "Karnataka High Court": re.compile(r"\b(karnataka\s+high\s*court|bangalore\s+high\s*court)\b", re.IGNORECASE),
    "Kerala High Court": re.compile(r"\b(kerala\s+high\s*court)\b", re.IGNORECASE),
    "Gujarat High Court": re.compile(r"\b(gujarat\s+high\s*court)\b", re.IGNORECASE),
    "Punjab and Haryana HC": re.compile(r"\b(punjab.+haryana\s+high\s*court|PHC)\b", re.IGNORECASE),
    "Telangana High Court": re.compile(r"\b(telangana\s+high\s*court|hyderabad\s+high\s*court)\b", re.IGNORECASE),
    "Rajasthan High Court": re.compile(r"\b(rajasthan\s+high\s*court)\b", re.IGNORECASE),
}

# Trend signal vocabulary in judgment text
_LIBERAL_SIGNALS = re.compile(
    r"\b(liberal(ly)?|broad(ly)?|expansive|protective|expanded|widened|"
    r"strengthened|reinfor|reinforced|progressive|favourable)\b",
    re.IGNORECASE,
)
_RESTRICTIVE_SIGNALS = re.compile(
    r"\b(restrict(ive|ed)?|narrow(ed|er|ly)?|limited|curtailed|declined|"
    r"refused|rejected|conservative|stricter|tightened)\b",
    re.IGNORECASE,
)
_CONFLICT_SIGNALS = re.compile(
    r"\b(conflict(ing)?|discord(ant)?|inconsistent|contrary|diverge|"
    r"differ(ent)?|contradict|split|division|bench differ)\b",
    re.IGNORECASE,
)
_SETTLED_SIGNALS = re.compile(
    r"\b(settled|well[- ]established|consistent(ly)?|uniform(ly)?|"
    r"follows|reaffirm(ed)?|reiterat|long[- ]standing|crystallised)\b",
    re.IGNORECASE,
)
_EMERGING_SIGNALS = re.compile(
    r"\b(emerging|recent(ly)?|new(ly)?|evolv(ing|ed)|shift(ed|ing)?|"
    r"trend(ing)?|growing|develop(ed|ing)|first time|landmark\s+(2[02][0-9]))\b",
    re.IGNORECASE,
)
_OVERRULED_SIGNALS = re.compile(
    r"\b(overrul(ed|ing)?|overturned|reversed by larger bench|per incuriam|"
    r"no longer good law|expressly overruled)\b",
    re.IGNORECASE,
)


def _extract_year(text: str) -> int | None:
    """Extract the most likely judgment year from text."""
    matches = _YEAR_PATTERN.findall(text)
    if matches:
        # prefer the most recent year that looks like a judgment year
        years = sorted([int(y) for y in matches], reverse=True)
        for y in years:
            if 1950 <= y <= 2025:
                return y
    return None


def _detect_hc_name(text: str) -> str:
    for name, pattern in _HC_NAMES.items():
        if pattern.search(text):
            return name
    return ""


def _source_to_trend_point(source: "RetrievedSource") -> CaseTrendPoint | None:
    """Convert a RetrievedSource to a CaseTrendPoint, or None if insufficient data."""
    title = source.title or ""
    excerpt = source.excerpt or ""
    combined = f"{title} {excerpt}"
    year = _extract_year(combined)
    if year is None:
        return None

    is_sc = bool(_SC_SIGNALS.search(combined))
    hc_name = "" if is_sc else _detect_hc_name(combined)
    court = "Supreme Court of India" if is_sc else (hc_name or "High Court")

    return CaseTrendPoint(
        case_name=title[:120],
        court=court,
        year=year,
        url=source.url or "",
        holding_snippet=excerpt[:300],
        is_sc=is_sc,
        hc_name=hc_name,
    )


# ── Trend scoring ─────────────────────────────────────────────────────────────

def _score_direction(text_corpus: str) -> TrendDirection:
    """Score the corpus for trend direction signals."""
    if _OVERRULED_SIGNALS.search(text_corpus):
        return TrendDirection.REVERSAL
    settled = len(_SETTLED_SIGNALS.findall(text_corpus))
    conflict = len(_CONFLICT_SIGNALS.findall(text_corpus))
    emerging = len(_EMERGING_SIGNALS.findall(text_corpus))
    liberal = len(_LIBERAL_SIGNALS.findall(text_corpus))
    restrictive = len(_RESTRICTIVE_SIGNALS.findall(text_corpus))

    total = settled + conflict + emerging + liberal + restrictive + 1
    if conflict / total > 0.30:
        return TrendDirection.CONFLICTING
    if settled / total > 0.35:
        return TrendDirection.SETTLED
    if emerging / total > 0.20:
        return TrendDirection.EMERGING
    if abs(liberal - restrictive) > 2:
        return TrendDirection.EVOLVING
    return TrendDirection.SETTLED


def _describe_direction(direction: TrendDirection, court: str, cases: list[CaseTrendPoint]) -> str:
    """Generate a 1-2 sentence narrative for a trend."""
    years = [c.year for c in cases]
    year_range = f"{min(years)}–{max(years)}" if years else "recent years"
    n = len(cases)

    narratives = {
        TrendDirection.SETTLED: (
            f"The {court} has taken a consistent position across {n} case(s) "
            f"in {year_range}, establishing a settled line of authority on this issue."
        ),
        TrendDirection.EMERGING: (
            f"An emerging trend is visible in {court} decisions from {year_range} "
            f"({n} case(s)), suggesting a shift in interpretation that has not yet "
            f"crystallised into settled law."
        ),
        TrendDirection.CONFLICTING: (
            f"There is a conflict in {court} decisions across {year_range} ({n} case(s)) — "
            f"different benches have reached inconsistent conclusions on this issue."
        ),
        TrendDirection.EVOLVING: (
            f"The {court} approach has been evolving across {year_range} ({n} case(s)), "
            f"with a gradual shift in interpretive direction."
        ),
        TrendDirection.REVERSAL: (
            f"A significant reversal occurred in {court} within {year_range} — "
            f"a larger bench overruled or departed from the earlier position."
        ),
        TrendDirection.INSUFFICIENT: (
            f"Insufficient case data ({n} case(s)) to identify a meaningful trend "
            f"for {court} in {year_range}."
        ),
    }
    return narratives.get(direction, f"Trend direction: {direction.value}.")


# ── Main analysis function ────────────────────────────────────────────────────

def analyze_trends(
    sources: "list[RetrievedSource]",
    notes: str = "",
    *,
    min_cases_for_trend: int = 2,
) -> TrendReport:
    """Analyse retrieved sources for judicial trends.

    Groups cases by court, scores each group for trend direction,
    and produces a structured TrendReport.

    Args:
        sources: Retrieved and (partially) validated sources.
        notes: Consolidated research notes (from compress_research).
        min_cases_for_trend: Minimum cases needed to assert a trend direction.
    """
    # Convert sources to trend points
    points: list[CaseTrendPoint] = []
    for s in sources:
        pt = _source_to_trend_point(s)
        if pt:
            points.append(pt)

    if not points:
        return TrendReport(
            overall_direction=TrendDirection.INSUFFICIENT,
            overall_description="No case data available for trend analysis.",
        )

    # Group by court
    sc_cases = [p for p in points if p.is_sc]
    hc_groups: dict[str, list[CaseTrendPoint]] = {}
    for p in points:
        if not p.is_sc and p.hc_name:
            hc_groups.setdefault(p.hc_name, []).append(p)

    court_trends: list[CourtTrend] = []
    all_corpus_parts: list[str] = [notes] + [p.holding_snippet for p in points]
    all_corpus = " ".join(all_corpus_parts).lower()

    # SC trend
    if sc_cases:
        sc_corpus = " ".join(p.holding_snippet for p in sc_cases)
        sc_dir = _score_direction(sc_corpus) if len(sc_cases) >= min_cases_for_trend else TrendDirection.INSUFFICIENT
        years = sorted(p.year for p in sc_cases)
        court_trends.append(CourtTrend(
            court_group="Supreme Court of India",
            direction=sc_dir,
            description=_describe_direction(sc_dir, "Supreme Court of India", sc_cases),
            cases=sc_cases,
            year_range=(min(years), max(years)),
        ))

    # HC trends
    for hc_name, hc_cases in sorted(hc_groups.items(), key=lambda x: -len(x[1])):
        hc_corpus = " ".join(p.holding_snippet for p in hc_cases)
        hc_dir = _score_direction(hc_corpus) if len(hc_cases) >= min_cases_for_trend else TrendDirection.INSUFFICIENT
        years = sorted(p.year for p in hc_cases)
        court_trends.append(CourtTrend(
            court_group=hc_name,
            direction=hc_dir,
            description=_describe_direction(hc_dir, hc_name, hc_cases),
            cases=hc_cases,
            year_range=(min(years), max(years)),
        ))

    # Detect SC vs HC divergence
    sc_trend_obj = next((t for t in court_trends if t.court_group == "Supreme Court of India"), None)
    for ct in court_trends:
        if ct.court_group == "Supreme Court of India":
            continue
        if (sc_trend_obj and sc_trend_obj.direction != TrendDirection.INSUFFICIENT
                and ct.direction not in (TrendDirection.INSUFFICIENT, sc_trend_obj.direction)):
            ct.diverges_from = "Supreme Court of India"

    # Overall direction
    overall_dir = _score_direction(all_corpus) if points else TrendDirection.INSUFFICIENT

    # Emerging signals from notes
    emerging: list[str] = []
    if "2024" in all_corpus or "2025" in all_corpus:
        emerging.append("Very recent judgments (2024-2025) may be shifting the established position.")
    if _CONFLICT_SIGNALS.search(all_corpus):
        emerging.append("Conflicting signals detected across different courts — resolution pending.")
    if _OVERRULED_SIGNALS.search(all_corpus):
        emerging.append("An earlier precedent appears to have been overruled — verify current status.")

    # Unresolved conflicts
    conflicts: list[str] = []
    diverging = [ct for ct in court_trends if ct.diverges_from]
    for ct in diverging:
        conflicts.append(
            f"{ct.court_group} appears to diverge from {ct.diverges_from} — "
            f"conflict pending higher bench resolution."
        )
    hc_conflicting = [ct for ct in court_trends if ct.direction == TrendDirection.CONFLICTING]
    for ct in hc_conflicting:
        conflicts.append(f"Internal conflict within {ct.court_group} decisions — bench size matters.")

    # Most recent landmark
    all_sorted = sorted(points, key=lambda p: p.year, reverse=True)
    recent_landmark = all_sorted[0].case_name if all_sorted else ""

    overall_desc = _build_overall_description(overall_dir, sc_cases, points)

    return TrendReport(
        overall_direction=overall_dir,
        overall_description=overall_desc,
        court_trends=court_trends,
        emerging_signals=emerging,
        unresolved_conflicts=conflicts,
        recent_landmark=recent_landmark,
    )


def _build_overall_description(
    direction: TrendDirection,
    sc_cases: list[CaseTrendPoint],
    all_cases: list[CaseTrendPoint],
) -> str:
    n_sc = len(sc_cases)
    n_all = len(all_cases)
    years = [c.year for c in all_cases]
    year_range = f"{min(years)}–{max(years)}" if years else "recent years"

    if direction == TrendDirection.SETTLED:
        return (
            f"Across {n_all} retrieved case(s) ({n_sc} SC, {n_all - n_sc} HC) from "
            f"{year_range}, the courts have taken a consistent and settled position on "
            f"this issue. The legal principle is well-established."
        )
    if direction == TrendDirection.EMERGING:
        return (
            f"An emerging shift is detectable across {n_all} case(s) from {year_range}. "
            f"Recent judgments are moving towards a new interpretive position, but the "
            f"change has not yet been crystallised by the Supreme Court."
        )
    if direction == TrendDirection.CONFLICTING:
        return (
            f"Conflicting positions exist across {n_all} case(s) ({year_range}). "
            f"Different courts or benches have reached divergent conclusions — "
            f"the issue remains unsettled pending authoritative Supreme Court resolution."
        )
    if direction == TrendDirection.REVERSAL:
        return (
            f"A significant reversal has occurred — an earlier precedent was overruled "
            f"or materially departed from within {year_range}. Older citations should "
            f"be verified for current good-law status."
        )
    if direction == TrendDirection.EVOLVING:
        return (
            f"The judicial approach has been evolving across {n_all} case(s) from "
            f"{year_range}, with an incremental shift in how courts apply the relevant "
            f"principle."
        )
    return (
        f"Trend analysis based on {n_all} case(s) from {year_range}. "
        f"Insufficient data to identify a definitive direction."
    )


# ── Formatting for memo ───────────────────────────────────────────────────────

def format_trend_report(report: TrendReport) -> str:
    """Format a TrendReport as a Markdown section for injection into the memo."""
    if report.overall_direction == TrendDirection.INSUFFICIENT:
        return (
            "**Judicial Trends:** Insufficient retrieved cases to identify a meaningful "
            "judicial trend. Independent research into post-2020 judgments is recommended."
        )

    lines: list[str] = []
    lines.append(f"**Overall direction:** {report.overall_direction.value}")
    lines.append(f"\n{report.overall_description}")

    if report.court_trends:
        lines.append("\n**Court-level trends:**")
        for ct in report.court_trends:
            if ct.direction == TrendDirection.INSUFFICIENT:
                continue
            years = f" ({ct.year_range[0]}–{ct.year_range[1]})" if ct.year_range else ""
            lines.append(f"\n- **{ct.court_group}** [{ct.direction.value}]{years}")
            lines.append(f"  {ct.description}")
            if ct.diverges_from:
                lines.append(
                    f"  ⚠ This court's position appears to diverge from {ct.diverges_from} — "
                    f"SC binding precedent should prevail (Article 141)."
                )

    if report.emerging_signals:
        lines.append("\n**Emerging signals:**")
        for sig in report.emerging_signals:
            lines.append(f"- {sig}")

    if report.unresolved_conflicts:
        lines.append("\n**Unresolved conflicts:**")
        for c in report.unresolved_conflicts:
            lines.append(f"- {c}")

    if report.recent_landmark:
        lines.append(f"\n**Most recent case in retrieved sources:** {report.recent_landmark}")

    return "\n".join(lines)
