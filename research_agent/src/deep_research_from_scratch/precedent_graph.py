"""Precedent Graph Construction — Problem 9.

Builds a lightweight citation authority graph from retrieved sources and notes.
Uses graph traversal to identify:
  - Landmark cases (frequently cited)
  - Overruling cases (that invalidate earlier authority)
  - Distinguishing cases (factual distinctions)
  - Leading authorities (highest-cited, highest-tier SC precedents)

No external graph library required — implemented as a plain dict-based graph
so there are no new dependencies.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from deep_research_from_scratch.source_registry import RetrievedSource


# ── Data Models ───────────────────────────────────────────────────────────────

@dataclass
class PrecedentNode:
    """A single case in the precedent graph."""
    case_id: str             # Normalised name used as graph key
    case_name: str           # Original display name
    url: str = ""
    year: int | None = None
    court: str = ""          # "SC" | "HC-Delhi" | etc.
    is_sc: bool = False
    citation: str = ""       # Neutral / SCC citation
    # Relationships
    cites: list[str] = field(default_factory=list)        # Cases this case cites
    cited_by: list[str] = field(default_factory=list)     # Cases that cite this case
    overrules: list[str] = field(default_factory=list)    # Earlier cases overruled
    overruled_by: list[str] = field(default_factory=list) # Later cases that overruled this
    distinguishes: list[str] = field(default_factory=list)


@dataclass
class PrecedentGraph:
    """The complete precedent graph."""
    nodes: dict[str, PrecedentNode] = field(default_factory=dict)

    def add_or_get(self, case_id: str, case_name: str = "", **kwargs) -> PrecedentNode:
        if case_id not in self.nodes:
            self.nodes[case_id] = PrecedentNode(
                case_id=case_id,
                case_name=case_name or case_id,
                **kwargs,
            )
        return self.nodes[case_id]

    def add_citation(self, from_id: str, to_id: str) -> None:
        """Record that case from_id cites case to_id."""
        if from_id in self.nodes and to_id in self.nodes:
            if to_id not in self.nodes[from_id].cites:
                self.nodes[from_id].cites.append(to_id)
            if from_id not in self.nodes[to_id].cited_by:
                self.nodes[to_id].cited_by.append(from_id)

    def citation_count(self, case_id: str) -> int:
        """Number of cases in the graph that cite this case."""
        node = self.nodes.get(case_id)
        return len(node.cited_by) if node else 0

    def landmark_cases(self, top_n: int = 5) -> list[PrecedentNode]:
        """Cases sorted by in-degree (how many other cases cite them)."""
        ranked = sorted(
            self.nodes.values(),
            key=lambda n: (len(n.cited_by), n.is_sc, -(n.year or 0)),
            reverse=True,
        )
        return ranked[:top_n]

    def overruled_cases(self) -> list[PrecedentNode]:
        """Cases that have been overruled by later authority."""
        return [n for n in self.nodes.values() if n.overruled_by]

    def leading_authorities(self, top_n: int = 3) -> list[PrecedentNode]:
        """Most authoritative SC cases (SC + high in-degree + no overruling)."""
        sc = [n for n in self.nodes.values() if n.is_sc and not n.overruled_by]
        return sorted(sc, key=lambda n: len(n.cited_by), reverse=True)[:top_n]


# ── Extraction helpers ────────────────────────────────────────────────────────

_YEAR_PATTERN = re.compile(r"\b(19[5-9]\d|20[0-2]\d)\b")
_CASE_NAME_PATTERN = re.compile(
    r"\b([A-Z][a-zA-Z\s&']+(?:v\.|vs\.?|versus)\s*[A-Z][a-zA-Z\s&']+)"
    r"(?:\s*,?\s*(?:\(\d{4}\)|\d{4}))?",
    re.UNICODE,
)
_SC_SIGNAL = re.compile(r"\b(supreme court|INSC|SCC|AIR\s*\d{4}\s*SC)\b", re.IGNORECASE)
_OVERRULE_SIGNAL = re.compile(r"\b(overrul(ed|ing)?|overturned|reversed by larger bench)\b", re.IGNORECASE)
_DISTINGUISH_SIGNAL = re.compile(r"\b(distinguish(ed|ing)?|factually distinct|inapplicable on facts)\b", re.IGNORECASE)
_CITE_SIGNAL = re.compile(
    r"relied\s+(?:upon|on)|followed|applied|cited|approved in|affirmed in",
    re.IGNORECASE,
)

# Known landmark cases (seed nodes for the graph)
_LANDMARK_SEEDS: dict[str, dict] = {
    "maneka gandhi v union of india": {
        "case_name": "Maneka Gandhi v. Union of India",
        "citation": "(1978) 1 SCC 248",
        "year": 1978,
        "is_sc": True,
        "court": "SC",
    },
    "kesavananda bharati v state of kerala": {
        "case_name": "Kesavananda Bharati v. State of Kerala",
        "citation": "(1973) 4 SCC 225",
        "year": 1973,
        "is_sc": True,
        "court": "SC-Constitution Bench",
    },
    "vishaka v state of rajasthan": {
        "case_name": "Vishaka v. State of Rajasthan",
        "citation": "(1997) 6 SCC 241",
        "year": 1997,
        "is_sc": True,
        "court": "SC",
    },
    "sk mittal v union of india": {
        "case_name": "S.K. Mittal v. Union of India",
        "year": 2001,
        "is_sc": True,
        "court": "SC",
    },
    "sanjay chandra v cbi": {
        "case_name": "Sanjay Chandra v. CBI",
        "citation": "(2012) 1 SCC 40",
        "year": 2012,
        "is_sc": True,
        "court": "SC",
    },
    "ongc v saw pipes": {
        "case_name": "ONGC v. Saw Pipes Ltd.",
        "citation": "(2003) 5 SCC 705",
        "year": 2003,
        "is_sc": True,
        "court": "SC",
    },
    "essar steel india v satish kumar gupta": {
        "case_name": "Essar Steel India Ltd. v. Satish Kumar Gupta",
        "citation": "(2020) 8 SCC 531",
        "year": 2020,
        "is_sc": True,
        "court": "SC",
    },
    "siddharam satlingappa mhetre v state of maharashtra": {
        "case_name": "Siddharam Satlingappa Mhetre v. State of Maharashtra",
        "citation": "(2011) 1 SCC 694",
        "year": 2011,
        "is_sc": True,
        "court": "SC",
    },
    "satender kumar antil v cbi": {
        "case_name": "Satender Kumar Antil v. CBI",
        "citation": "(2022) 10 SCC 51",
        "year": 2022,
        "is_sc": True,
        "court": "SC",
    },
    "vijay madanlal choudhary v union of india": {
        "case_name": "Vijay Madanlal Choudhary v. Union of India",
        "citation": "(2022) 9 SCC 1",
        "year": 2022,
        "is_sc": True,
        "court": "SC",
    },
}


def _normalise_case_id(name: str) -> str:
    """Create a stable, lowercase, whitespace-normalised case identifier."""
    # Remove citations in brackets
    clean = re.sub(r"\(?\d{4}\)?\s*\d*\s*SCC\s*\d*", "", name, flags=re.IGNORECASE)
    clean = re.sub(r"AIR\s*\d{4}\s*SC\s*\d*", "", clean, flags=re.IGNORECASE)
    clean = re.sub(r"\s+", " ", clean).strip().lower()
    # Remove trailing punctuation
    clean = clean.rstrip(".,;:")
    return clean


def _extract_year_from_text(text: str) -> int | None:
    m = _YEAR_PATTERN.search(text)
    if m:
        y = int(m.group(1))
        if 1950 <= y <= 2025:
            return y
    return None


def _extract_case_names(text: str) -> list[str]:
    """Extract case names from a text block."""
    matches = _CASE_NAME_PATTERN.findall(text)
    return [m.strip() for m in matches if len(m.strip()) > 10]


# ── Graph builder ─────────────────────────────────────────────────────────────

def build_precedent_graph(
    sources: "list[RetrievedSource]",
    notes: str = "",
) -> PrecedentGraph:
    """Build a precedent graph from retrieved sources and compressed notes.

    1. Seeds the graph with known Indian landmark cases.
    2. Adds all retrieved source case-names as nodes.
    3. Scans excerpts and notes for citation relationships
       (overrules, distinguishes, followed, cited).
    4. Returns the populated graph.
    """
    graph = PrecedentGraph()

    # Seed with landmark cases
    for case_id, attrs in _LANDMARK_SEEDS.items():
        graph.add_or_get(case_id, **attrs)

    # Add retrieved sources as nodes
    for s in sources:
        title = s.title or ""
        excerpt = s.excerpt or ""
        combined = f"{title} {excerpt}"
        if not title:
            continue
        case_id = _normalise_case_id(title)
        year = _extract_year_from_text(combined)
        is_sc = bool(_SC_SIGNAL.search(combined))
        court = "SC" if is_sc else "HC"
        node = graph.add_or_get(case_id, case_name=title, url=s.url or "", year=year, is_sc=is_sc, court=court)
        # Enrich with citation if available
        if not node.citation:
            m = re.search(r"\(\d{4}\)\s*\d+\s*SCC\s*\d+|AIR\s*\d{4}\s*SC\s*\d+", combined)
            if m:
                node.citation = m.group(0)

    # Scan all text for citation relationships
    all_text = notes + "\n" + "\n".join((s.excerpt or "") for s in sources)
    _scan_for_relationships(graph, all_text)

    return graph


def _scan_for_relationships(graph: PrecedentGraph, text: str) -> None:
    """Scan text for citation relationship signals and update the graph."""
    sentences = re.split(r"[.;]\s+", text)
    for sent in sentences:
        sent_lower = sent.lower()

        # Detect overruling
        if _OVERRULE_SIGNAL.search(sent):
            names = _extract_case_names(sent)
            if len(names) >= 2:
                from_id = _normalise_case_id(names[0])
                to_id = _normalise_case_id(names[1])
                if from_id in graph.nodes and to_id in graph.nodes:
                    if to_id not in graph.nodes[from_id].overrules:
                        graph.nodes[from_id].overrules.append(to_id)
                    if from_id not in graph.nodes[to_id].overruled_by:
                        graph.nodes[to_id].overruled_by.append(from_id)

        # Detect distinguishing
        elif _DISTINGUISH_SIGNAL.search(sent):
            names = _extract_case_names(sent)
            if len(names) >= 2:
                from_id = _normalise_case_id(names[0])
                to_id = _normalise_case_id(names[1])
                if from_id in graph.nodes and to_id in graph.nodes:
                    if to_id not in graph.nodes[from_id].distinguishes:
                        graph.nodes[from_id].distinguishes.append(to_id)

        # Detect general citation
        elif _CITE_SIGNAL.search(sent):
            names = _extract_case_names(sent)
            if len(names) >= 2:
                from_id = _normalise_case_id(names[0])
                to_id = _normalise_case_id(names[1])
                if from_id != to_id:
                    graph.add_citation(from_id, to_id)


# ── Summary formatters ────────────────────────────────────────────────────────

def format_precedent_summary(graph: PrecedentGraph, top_n: int = 5) -> str:
    """Format the precedent graph analysis as a Markdown block for the memo."""
    if not graph.nodes:
        return "No precedent graph data available."

    lines: list[str] = []

    landmarks = graph.landmark_cases(top_n)
    if landmarks:
        lines.append("**Leading Authorities (by citation frequency):**")
        for node in landmarks:
            count = graph.citation_count(node.case_id)
            status = ""
            if node.overruled_by:
                overruler = graph.nodes.get(node.overruled_by[0])
                status = f" ⚠ Overruled by {overruler.case_name if overruler else node.overruled_by[0]}"
            citation = f" ({node.citation})" if node.citation else ""
            year = f" [{node.year}]" if node.year else ""
            lines.append(
                f"  - {node.case_name}{citation}{year} — cited by {count} case(s){status}"
            )

    overruled = graph.overruled_cases()
    if overruled:
        lines.append("\n**Overruled / No-longer-good-law Authorities:**")
        for node in overruled:
            overruler = graph.nodes.get(node.overruled_by[0]) if node.overruled_by else None
            lines.append(
                f"  - ~~{node.case_name}~~ — overruled by "
                f"{overruler.case_name if overruler else 'a later bench'}"
            )

    leading = graph.leading_authorities(3)
    if leading and landmarks:  # only add if we have more to say
        top_ids = {n.case_id for n in landmarks}
        extra = [n for n in leading if n.case_id not in top_ids]
        if extra:
            lines.append("\n**Primary SC Authorities (unoverruled):**")
            for node in extra:
                citation = f" ({node.citation})" if node.citation else ""
                year = f" [{node.year}]" if node.year else ""
                lines.append(f"  - {node.case_name}{citation}{year}")

    return "\n".join(lines) if lines else "Precedent graph built but no notable relationships detected."
