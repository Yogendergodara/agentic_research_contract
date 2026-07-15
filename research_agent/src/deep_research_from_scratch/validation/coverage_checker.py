"""Phase 6 — Coverage completeness checker.

Enhanced in the law-firm-grade upgrade to support research-type-specific
legal coverage dimensions (Problems 5, 6, 7).

Legal type dimensions:
  Case Law Research         → statute + SC landmark + SC recent + HC + principles
  Statutory Interpretation  → statute text + scope + exceptions + amendment status
  Compliance Assessment     → obligations + penalties + enforcement + gaps
  Due Diligence             → risk categories + severity + exposure + recommendations
  Regulatory Research       → regulator + obligations + penalties + circulars
  Corporate Advisory        → Companies Act + director duties + NCLT + governance
  Employment Advisory       → ID Act + termination + remedies + employer duties
  Litigation Strategy       → cause of action + jurisdiction + limitation + remedies
  Risk Assessment           → risks + severity + likelihood + mitigation
"""

from __future__ import annotations

import re

from deep_research_from_scratch.config import config as app_config
from deep_research_from_scratch.source_registry import RetrievedSource
from deep_research_from_scratch.validation.domains import get_domain_adapter
from deep_research_from_scratch.validation.models import CoverageDimension, CoverageReport

_COVERAGE_DIMENSIONS = [
    "core_concepts",
    "key_facts",
    "major_arguments",
    "alternative_viewpoints",
    "risks",
    "limitations",
    "recent_developments",
    "open_questions",
]

_DIMENSION_LABELS = {
    "core_concepts": "Core Concepts",
    "key_facts": "Key Facts",
    "major_arguments": "Major Arguments",
    "alternative_viewpoints": "Alternative Viewpoints",
    "risks": "Risks",
    "limitations": "Limitations",
    "recent_developments": "Recent Developments",
    "open_questions": "Open Questions",
}

# ── Legal research type → mandatory coverage dimensions ──────────────────────
# These are appended to the standard dimensions for type-specific completeness.

_LEGAL_TYPE_COVERAGE: dict[str, list[str]] = {
    "Case Law Research": [
        "Governing Statute",
        "Supreme Court Landmark Precedent",
        "Recent SC Precedent (post-2020)",
        "High Court Authority",
        "Legal Test / Principle",
        "Current Legal Position",
    ],
    "Statutory Interpretation": [
        "Statutory Text",
        "Scope and Applicability",
        "Supreme Court Interpretation",
        "Exceptions and Provisos",
        "Amendment and Current Status",
    ],
    "Compliance Assessment": [
        "Applicable Regulations",
        "Obligations",
        "Penalties",
        "Enforcement Mechanism",
        "Compliance Gaps",
        "Remediation Steps",
    ],
    "Due Diligence": [
        "Regulatory Risk",
        "Litigation Risk",
        "Contract Risk",
        "Corporate Governance Risk",
        "Operational Risk",
        "Findings and Recommendation",
    ],
    "Regulatory Research": [
        "Regulatory Body",
        "Primary Statute",
        "Regulatory Obligations",
        "Licence / Registration Requirements",
        "Penalties for Non-Compliance",
        "Enforcement Actions",
    ],
    "Corporate Advisory": [
        "Companies Act Obligations",
        "Director Duties",
        "NCLT / NCLAT Exposure",
        "Regulatory Compliance",
        "Corporate Governance",
        "Risk Assessment",
    ],
    "Employment Advisory": [
        "Applicable Employment Statute",
        "Employer Obligations",
        "Termination Procedure",
        "Employee Remedies",
        "Industrial Dispute Risk",
        "Current Legal Position",
    ],
    "Litigation Strategy": [
        "Cause of Action",
        "Jurisdiction and Forum",
        "Limitation Period",
        "Governing Law",
        "Litigation Risks",
        "Available Remedies",
        "Interim Relief",
    ],
    "Risk Assessment": [
        "Risks",
        "Severity",
        "Likelihood",
        "Mitigation",
    ],
    # Generic legal fallback
    "Research Investigation": [
        "Governing Statute",
        "Controlling Precedent",
        "Current Legal Position",
    ],
}


def _dimension_keywords(name: str) -> set[str]:
    mapping = {
        "core_concepts": {"definition", "concept", "framework", "principle", "scope"},
        "key_facts": {"fact", "held", "rule", "section", "statute", "judgment"},
        "major_arguments": {"argument", "reasoning", "analysis", "issue", "question"},
        "alternative_viewpoints": {"contrary", "conflict", "dissent", "alternative", "counter"},
        "risks": {"risk", "penalty", "liability", "consequence", "exposure"},
        "limitations": {"limit", "exception", "qualification", "restrict", "caveat"},
        "recent_developments": {"2020", "2021", "2022", "2023", "2024", "2025", "recent", "amendment"},
        "open_questions": {"uncertain", "unsettled", "pending", "open", "debate"},
    }
    return mapping.get(name, set())


def _source_usable(source: RetrievedSource) -> bool:
    val = source.validation
    if val is None:
        return True
    if hasattr(val, "usable"):
        return bool(val.usable)
    return bool(val.get("usable", True))


def _custom_dimension_keywords(label: str) -> set[str]:
    """Derive simple keyword tokens from a research-type coverage label.

    e.g. "Risk Categories" -> {"risk", "categories"}. Short stopword-like tokens
    are dropped so a one-word match still signals real coverage.
    """
    tokens = {t for t in re.findall(r"[a-z]+", label.lower()) if len(t) >= 3}
    return tokens


def get_legal_coverage_dimensions(research_type: str) -> list[str]:
    """Return mandatory coverage dimensions for a legal research type.

    Falls back to an empty list if the type is not in the legal catalogue.
    """
    return _LEGAL_TYPE_COVERAGE.get(research_type, [])


def check_coverage(
    research_brief: str,
    sources: list[RetrievedSource],
    notes: list[str] | None = None,
    required_dimensions: list[str] | None = None,
    research_type: str | None = None,
) -> CoverageReport:
    """Evaluate topic coverage across standard + research-type dimensions.

    ``required_dimensions`` are the type-specific coverage targets (Phase 4),
    e.g. ["Similarities", "Differences", "Tradeoffs", "Conclusion"] for a
    Comparative Analysis. When provided, they are appended to the standard
    dimensions so an answer is only "complete" once the type-critical dimensions
    are evidenced.

    ``research_type`` (new) — if provided and matches a legal type in the
    catalogue, injects the legal-type-specific mandatory dimensions automatically
    (in addition to any ``required_dimensions`` passed explicitly).
    """
    # Auto-inject legal type dimensions
    extra: list[str] = []
    if research_type:
        extra = get_legal_coverage_dimensions(research_type)
    all_required = list(required_dimensions or []) + [
        d for d in extra if d not in (required_dimensions or [])
    ]
    required_dimensions = all_required or None
    adapter = get_domain_adapter(app_config.VALIDATION_DOMAIN)
    brief_kw = adapter.extract_keywords(research_brief)
    corpus_parts = [research_brief] + (notes or [])
    for src in sources:
        if _source_usable(src):
            corpus_parts.append(f"{src.title} {src.excerpt}")
    corpus = " ".join(corpus_parts).lower()
    corpus_kw = adapter.extract_keywords(corpus)

    dimensions: list[CoverageDimension] = []
    covered_count = 0

    for dim_name in _COVERAGE_DIMENSIONS:
        dim_kw = _dimension_keywords(dim_name)
        overlap = dim_kw & (corpus_kw | brief_kw)
        source_ids = [
            s.source_index
            for s in sources
            if _source_usable(s)
            and any(k in f"{s.title} {s.excerpt}".lower() for k in dim_kw)
        ]
        covered = len(overlap) >= 1 or len(source_ids) >= 1
        if dim_name == "recent_developments":
            covered = covered or bool(re.search(r"\b202[0-5]\b", corpus))
        if covered:
            covered_count += 1
        gap = ""
        if not covered:
            gap = f"Insufficient evidence for {_DIMENSION_LABELS[dim_name]}"
        dimensions.append(
            CoverageDimension(
                name=_DIMENSION_LABELS[dim_name],
                covered=covered,
                evidence_source_ids=source_ids,
                gap_description=gap,
            )
        )

    # Phase 4 — research-type required dimensions (deduped against standard ones).
    existing_labels = {d.name.lower() for d in dimensions}
    total_dims = len(_COVERAGE_DIMENSIONS)
    for label in required_dimensions or []:
        if not label or label.lower() in existing_labels:
            continue
        existing_labels.add(label.lower())
        total_dims += 1
        dim_kw = _custom_dimension_keywords(label)
        source_ids = [
            s.source_index
            for s in sources
            if _source_usable(s)
            and any(k in f"{s.title} {s.excerpt}".lower() for k in dim_kw)
        ]
        covered = bool(dim_kw & (corpus_kw | brief_kw)) or any(
            k in corpus for k in dim_kw
        ) or len(source_ids) >= 1
        if covered:
            covered_count += 1
        dimensions.append(
            CoverageDimension(
                name=label,
                covered=covered,
                evidence_source_ids=source_ids,
                gap_description="" if covered else f"Insufficient evidence for {label}",
            )
        )

    coverage_pct = (covered_count / total_dims) * 100 if total_dims else 0.0
    missing = [d.gap_description for d in dimensions if not d.covered and d.gap_description]

    return CoverageReport(
        dimensions=dimensions,
        coverage_pct=round(coverage_pct, 1),
        missing_areas=missing,
    )


def build_gap_queries(coverage: CoverageReport, research_brief: str) -> list[str]:
    """Generate targeted search queries for missing coverage areas."""
    if coverage.coverage_pct >= app_config.MIN_COVERAGE_SCORE:
        return []
    queries: list[str] = []
    for dim in coverage.dimensions:
        if not dim.covered:
            queries.append(f"{research_brief} {dim.name}")
    return queries[:3]
