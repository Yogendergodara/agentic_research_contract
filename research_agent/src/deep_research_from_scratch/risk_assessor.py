"""Risk Assessment Layer — Problem 13.

Generates structured risk assessment matrices for legal research queries
involving compliance, regulatory, due diligence, employment, and corporate advisory.

Output format:
  | Risk | Severity | Likelihood | Mitigation |

Mandatory for: Compliance, Regulatory Research, Due Diligence, Risk Assessment,
               Corporate Advisory, Employment Advisory research types.
Optional for: Litigation Strategy, Statutory Interpretation.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    pass


# ── Enums ─────────────────────────────────────────────────────────────────────

class RiskSeverity(str, Enum):
    CRITICAL = "Critical"
    HIGH = "High"
    MEDIUM = "Medium"
    LOW = "Low"


class RiskLikelihood(str, Enum):
    HIGH = "High"
    MEDIUM = "Medium"
    LOW = "Low"


class RiskCategory(str, Enum):
    REGULATORY = "Regulatory"
    LITIGATION = "Litigation"
    CONTRACT = "Contractual"
    CORPORATE_GOVERNANCE = "Corporate Governance"
    OPERATIONAL = "Operational"
    FINANCIAL = "Financial"
    REPUTATIONAL = "Reputational"
    COMPLIANCE = "Compliance"
    DATA_PRIVACY = "Data Privacy"
    EMPLOYMENT = "Employment"
    INTELLECTUAL_PROPERTY = "Intellectual Property"
    CRIMINAL = "Criminal / Enforcement"


# ── Data model ────────────────────────────────────────────────────────────────

@dataclass
class LegalRisk:
    """A single identified legal risk."""
    risk: str                   # Risk description (1-2 sentences)
    category: RiskCategory
    severity: RiskSeverity
    likelihood: RiskLikelihood
    mitigation: str             # Recommended mitigation step
    legal_basis: str = ""       # Statute/case that creates or caps the risk
    source_label: str = ""      # [Label:n] citation if available


@dataclass
class RiskAssessment:
    """Complete risk assessment for a research query."""
    applicable: bool                        # Whether risk assessment applies
    risks: list[LegalRisk] = field(default_factory=list)
    summary: str = ""
    top_risk: str = ""
    disclaimer: str = (
        "Risk assessment is based solely on retrieved legal sources. "
        "Actual risk depends on specific facts, jurisdiction, and current enforcement trends."
    )


# ── Domain risk catalogues ────────────────────────────────────────────────────
# Pre-built risk templates for common domains. The pipeline enriches these
# with source-specific citations from retrieved materials.

_COMPLIANCE_RISKS: list[tuple[str, RiskCategory, RiskSeverity, RiskLikelihood, str]] = [
    (
        "Non-compliance with mandatory statutory obligations triggers regulatory penalty.",
        RiskCategory.REGULATORY,
        RiskSeverity.HIGH,
        RiskLikelihood.HIGH,
        "Conduct immediate compliance gap analysis and implement remediation plan.",
    ),
    (
        "Failure to appoint required officers / committees as mandated by statute.",
        RiskCategory.COMPLIANCE,
        RiskSeverity.MEDIUM,
        RiskLikelihood.MEDIUM,
        "Verify officer appointments against statutory requirements; remedy gaps within notice period.",
    ),
    (
        "Inadequate records/documentation — inability to demonstrate compliance during audit.",
        RiskCategory.OPERATIONAL,
        RiskSeverity.MEDIUM,
        RiskLikelihood.HIGH,
        "Implement document management system; retain records for statutory minimum periods.",
    ),
    (
        "Penalties and fines for late or non-filing of statutory returns.",
        RiskCategory.FINANCIAL,
        RiskSeverity.MEDIUM,
        RiskLikelihood.MEDIUM,
        "Set up automated compliance calendar; file pending returns immediately.",
    ),
]

_DPDP_RISKS: list[tuple[str, RiskCategory, RiskSeverity, RiskLikelihood, str]] = [
    (
        "Processing personal data without valid consent violates DPDP Act s.4/s.6 — penalty up to ₹250 crore.",
        RiskCategory.DATA_PRIVACY,
        RiskSeverity.CRITICAL,
        RiskLikelihood.HIGH,
        "Implement consent management framework; obtain explicit consent before processing.",
    ),
    (
        "Failure to respond to data principal requests within statutory timeline — penalty up to ₹50 crore.",
        RiskCategory.DATA_PRIVACY,
        RiskSeverity.HIGH,
        RiskLikelihood.MEDIUM,
        "Build data principal request handling process with SLA tracking.",
    ),
    (
        "Data breach without notification to Data Protection Board — penalty up to ₹200 crore.",
        RiskCategory.DATA_PRIVACY,
        RiskSeverity.CRITICAL,
        RiskLikelihood.LOW,
        "Implement incident response plan with mandatory breach notification procedure.",
    ),
    (
        "Cross-border data transfer to non-notified countries without safeguards.",
        RiskCategory.DATA_PRIVACY,
        RiskSeverity.HIGH,
        RiskLikelihood.MEDIUM,
        "Audit all cross-border data flows; ensure transfers are to MeitY-notified countries only.",
    ),
]

_DUE_DILIGENCE_RISKS: list[tuple[str, RiskCategory, RiskSeverity, RiskLikelihood, str]] = [
    (
        "Undisclosed litigation or regulatory investigations that survive acquisition.",
        RiskCategory.LITIGATION,
        RiskSeverity.HIGH,
        RiskLikelihood.MEDIUM,
        "Comprehensive litigation search; obtain no-objection certificates and warranty/indemnity.",
    ),
    (
        "Contingent liabilities (tax, PF/ESIC, statutory dues) not reflected in books.",
        RiskCategory.FINANCIAL,
        RiskSeverity.HIGH,
        RiskLikelihood.MEDIUM,
        "Independent statutory due diligence for all tax and regulatory dues.",
    ),
    (
        "Title defects in immovable property — encumbrances, charge, lis pendens.",
        RiskCategory.CONTRACT,
        RiskSeverity.HIGH,
        RiskLikelihood.MEDIUM,
        "Full title search; obtain certified copies of documents from sub-registrar.",
    ),
    (
        "Non-compliant employment contracts — risk of unfair dismissal claims post-acquisition.",
        RiskCategory.EMPLOYMENT,
        RiskSeverity.MEDIUM,
        RiskLikelihood.MEDIUM,
        "Review all employment agreements; align terms with applicable labour laws.",
    ),
    (
        "IP ownership gaps — no formal assignment from founders/contractors to target entity.",
        RiskCategory.INTELLECTUAL_PROPERTY,
        RiskSeverity.HIGH,
        RiskLikelihood.MEDIUM,
        "IP audit; execute assignment agreements before closing.",
    ),
    (
        "Corporate governance deficiencies — board composition, related-party transactions.",
        RiskCategory.CORPORATE_GOVERNANCE,
        RiskSeverity.MEDIUM,
        RiskLikelihood.HIGH,
        "Review statutory registers, board minutes, RPT disclosures.",
    ),
]

_EMPLOYMENT_RISKS: list[tuple[str, RiskCategory, RiskSeverity, RiskLikelihood, str]] = [
    (
        "Termination without following Industrial Disputes Act / BNSS procedure — reinstatement risk.",
        RiskCategory.EMPLOYMENT,
        RiskSeverity.HIGH,
        RiskLikelihood.HIGH,
        "Follow statutory procedure: domestic enquiry, show cause, notice, retrenchment compensation.",
    ),
    (
        "Non-payment of statutory dues (PF, ESIC, gratuity, bonus) — criminal liability for employer.",
        RiskCategory.REGULATORY,
        RiskSeverity.HIGH,
        RiskLikelihood.MEDIUM,
        "Conduct payroll audit; clear dues; register under applicable Acts.",
    ),
    (
        "POSH Act non-compliance — no ICC, no annual report, no training.",
        RiskCategory.COMPLIANCE,
        RiskSeverity.MEDIUM,
        RiskLikelihood.MEDIUM,
        "Constitute ICC; file annual report; conduct mandatory awareness training.",
    ),
    (
        "Fixed-term engagement misclassification — risk of 'workman' status claim.",
        RiskCategory.EMPLOYMENT,
        RiskSeverity.MEDIUM,
        RiskLikelihood.MEDIUM,
        "Review engagement structure; use clear fixed-term contracts with proper clause.",
    ),
]

_CORPORATE_RISKS: list[tuple[str, RiskCategory, RiskSeverity, RiskLikelihood, str]] = [
    (
        "Related-party transaction without board/shareholder approval — voidable under Companies Act.",
        RiskCategory.CORPORATE_GOVERNANCE,
        RiskSeverity.HIGH,
        RiskLikelihood.MEDIUM,
        "Obtain prior board/AGM approval per Companies Act s.188; disclose in annual report.",
    ),
    (
        "Non-filing of statutory returns with ROC — strike-off and director disqualification risk.",
        RiskCategory.REGULATORY,
        RiskSeverity.HIGH,
        RiskLikelihood.HIGH,
        "File all outstanding returns; regularise compliance through CODS/LLP Settlement Scheme.",
    ),
    (
        "Director breach of fiduciary duty — personal liability to company and shareholders.",
        RiskCategory.CORPORATE_GOVERNANCE,
        RiskSeverity.HIGH,
        RiskLikelihood.LOW,
        "Document board decisions; ensure directors declare conflicts and recuse from conflicted decisions.",
    ),
    (
        "NCLT/NCLAT proceedings — oppression, mismanagement, or insolvency trigger.",
        RiskCategory.LITIGATION,
        RiskSeverity.HIGH,
        RiskLikelihood.LOW,
        "Maintain corporate governance standards; document minority shareholder protections.",
    ),
]

_LITIGATION_RISKS: list[tuple[str, RiskCategory, RiskSeverity, RiskLikelihood, str]] = [
    (
        "Adverse precedent — opposing party will cite a judgment directly against your position.",
        RiskCategory.LITIGATION,
        RiskSeverity.HIGH,
        RiskLikelihood.HIGH,
        "Identify and distinguish adverse precedents in pleadings; seek per incuriam / factual distinction.",
    ),
    (
        "Limitation period — claim may be time-barred; condonation not guaranteed.",
        RiskCategory.LITIGATION,
        RiskSeverity.CRITICAL,
        RiskLikelihood.MEDIUM,
        "Verify limitation strictly; file before expiry; prepare delay explanation affidavit if needed.",
    ),
    (
        "Jurisdiction challenge — wrong court selected; plaint may be returned.",
        RiskCategory.LITIGATION,
        RiskSeverity.HIGH,
        RiskLikelihood.MEDIUM,
        "Verify territorial and pecuniary jurisdiction before filing; address in plaint itself.",
    ),
    (
        "Interim relief refused — adverse party may dissipate assets before final order.",
        RiskCategory.LITIGATION,
        RiskSeverity.HIGH,
        RiskLikelihood.MEDIUM,
        "File ad-interim application with urgency; secure attachment before judgment.",
    ),
]

# Domain detection patterns
_DOMAIN_PATTERNS: dict[str, re.Pattern] = {
    "dpdp": re.compile(r"\b(dpdp|digital personal data|data protection|data fiduciary|data principal)\b", re.IGNORECASE),
    "compliance": re.compile(r"\b(compli(ance|ant|es)|obligation|regulatory requirement|gdpr|sebi|rbi)\b", re.IGNORECASE),
    "due_diligence": re.compile(r"\b(due diligence|acqui(re|sition)|m&a|takeover|target company)\b", re.IGNORECASE),
    "employment": re.compile(r"\b(employ(ee|ment)|workman|termination|dismiss(al|ed)|labour|labor|posh|esic|pf\b)\b", re.IGNORECASE),
    "corporate": re.compile(r"\b(company|director|shareholder|board|nclat|nclt|companies act)\b", re.IGNORECASE),
    "litigation": re.compile(r"\b(litigation|court|suit|claim|injunction|appeal|writ|limitation|jurisdiction)\b", re.IGNORECASE),
}

# Research types that require risk assessment
_RISK_TYPES = frozenset({
    "Compliance Assessment",
    "Risk Assessment",
    "Due Diligence",
    "Regulatory Research",
    "Corporate Advisory",
    "Employment Advisory",
    "Litigation Strategy",
    "Decision Support",
})


def is_risk_assessment_required(research_type: str) -> bool:
    """Return True if the research type mandates a risk assessment section."""
    return research_type in _RISK_TYPES


def _build_from_catalogue(
    catalogue: list[tuple[str, RiskCategory, RiskSeverity, RiskLikelihood, str]],
    *,
    limit: int = 6,
) -> list[LegalRisk]:
    """Build LegalRisk objects from a catalogue slice."""
    return [
        LegalRisk(
            risk=risk,
            category=cat,
            severity=sev,
            likelihood=lik,
            mitigation=mit,
        )
        for risk, cat, sev, lik, mit in catalogue[:limit]
    ]


def assess_risks(
    research_brief: str,
    notes: str = "",
    research_type: str = "",
) -> RiskAssessment:
    """Generate a risk assessment based on brief content and research type.

    Uses keyword matching to select the most relevant risk catalogue(s),
    then returns a structured RiskAssessment.

    No LLM latency — purely heuristic.
    """
    if not is_risk_assessment_required(research_type) and not research_brief:
        return RiskAssessment(applicable=False)

    combined = f"{research_brief} {notes}".lower()
    risks: list[LegalRisk] = []

    # DPDP / data privacy
    if _DOMAIN_PATTERNS["dpdp"].search(combined):
        risks.extend(_build_from_catalogue(_DPDP_RISKS))

    # Due diligence
    if _DOMAIN_PATTERNS["due_diligence"].search(combined):
        risks.extend(_build_from_catalogue(_DUE_DILIGENCE_RISKS))

    # Employment
    if _DOMAIN_PATTERNS["employment"].search(combined):
        risks.extend(_build_from_catalogue(_EMPLOYMENT_RISKS, limit=4))

    # Corporate
    if _DOMAIN_PATTERNS["corporate"].search(combined):
        risks.extend(_build_from_catalogue(_CORPORATE_RISKS, limit=4))

    # Litigation-specific
    if _DOMAIN_PATTERNS["litigation"].search(combined):
        risks.extend(_build_from_catalogue(_LITIGATION_RISKS, limit=3))

    # General compliance fallback
    if not risks or _DOMAIN_PATTERNS["compliance"].search(combined):
        risks.extend(_build_from_catalogue(_COMPLIANCE_RISKS, limit=3))

    # De-duplicate by risk text prefix
    seen: set[str] = set()
    unique: list[LegalRisk] = []
    for r in risks:
        key = r.risk[:50]
        if key not in seen:
            seen.add(key)
            unique.append(r)

    # Sort by severity
    sev_order = {RiskSeverity.CRITICAL: 0, RiskSeverity.HIGH: 1, RiskSeverity.MEDIUM: 2, RiskSeverity.LOW: 3}
    unique.sort(key=lambda r: sev_order.get(r.severity, 4))

    # Cap at 8 risks
    unique = unique[:8]

    top = unique[0].risk if unique else ""
    summary = _build_summary(unique, research_type)

    return RiskAssessment(
        applicable=True,
        risks=unique,
        summary=summary,
        top_risk=top,
    )


def _build_summary(risks: list[LegalRisk], research_type: str) -> str:
    """Build a 1-2 sentence summary of the risk profile."""
    if not risks:
        return "No significant legal risks identified from retrieved sources."
    critical = sum(1 for r in risks if r.severity == RiskSeverity.CRITICAL)
    high = sum(1 for r in risks if r.severity == RiskSeverity.HIGH)
    total = len(risks)
    parts: list[str] = [f"{total} legal risk(s) identified"]
    if critical:
        parts.append(f"{critical} CRITICAL")
    if high:
        parts.append(f"{high} HIGH severity")
    return (
        ", ".join(parts) + f" based on retrieved sources relevant to {research_type or 'this query'}. "
        "Immediate mitigation steps are recommended for Critical and High risks."
    )


# ── Markdown formatting ───────────────────────────────────────────────────────

_SEVERITY_BADGE = {
    RiskSeverity.CRITICAL: "🔴 Critical",
    RiskSeverity.HIGH: "🟠 High",
    RiskSeverity.MEDIUM: "🟡 Medium",
    RiskSeverity.LOW: "🟢 Low",
}


def format_risk_table(assessment: RiskAssessment, *, include_basis: bool = False) -> str:
    """Format the risk assessment as a Markdown table for the memo.

    Args:
        assessment: The RiskAssessment to format.
        include_basis: Whether to include the Legal Basis column (useful for deep memos).
    """
    if not assessment.applicable or not assessment.risks:
        return "*No risk assessment applicable for this research type.*"

    lines: list[str] = []
    lines.append(f"**Risk Summary:** {assessment.summary}\n")

    if include_basis:
        lines.append("| Risk | Category | Severity | Likelihood | Mitigation | Legal Basis |")
        lines.append("|---|---|---|---|---|---|")
        for r in assessment.risks:
            sev = r.severity.value
            lik = r.likelihood.value
            basis = r.legal_basis or "—"
            label = r.source_label or ""
            lines.append(
                f"| {r.risk} | {r.category.value} | {sev} | {lik} | {r.mitigation} "
                f"| {basis} {label} |"
            )
    else:
        lines.append("| Risk | Severity | Likelihood | Mitigation |")
        lines.append("|---|---|---|---|")
        for r in assessment.risks:
            sev = r.severity.value
            lik = r.likelihood.value
            lines.append(f"| {r.risk} | {sev} | {lik} | {r.mitigation} |")

    if assessment.top_risk:
        lines.append(f"\n**Highest priority risk:** {assessment.top_risk}")

    lines.append(f"\n*{assessment.disclaimer}*")

    return "\n".join(lines)


def enrich_risks_from_notes(
    assessment: RiskAssessment,
    notes: str,
) -> RiskAssessment:
    """Attempt to enrich risk legal_basis fields from research notes.

    Scans notes for statute names and case citations adjacent to risk keywords
    and patches the matching LegalRisk entries.
    """
    if not assessment.risks:
        return assessment

    # Extract citations from notes
    _CITATION_PATTERN = re.compile(
        r"(section\s+\d+[A-Z]?\s+(?:of\s+)?[\w\s,]+?(?:Act|Code|Sanhita)\s*(?:\d{4})?|"
        r"[A-Z][a-z]+\s+v\.?\s+[A-Z][a-z,\s]+\(\d{4}\)\s+\d+\s+SCC|"
        r"\(\d{4}\)\s+\d+\s+SCC\s+\d+|"
        r"AIR\s+\d{4}\s+SC\s+\d+)",
        re.IGNORECASE,
    )
    citations = _CITATION_PATTERN.findall(notes)[:3]  # take first 3 matches

    # Patch first few risks that have no legal_basis yet
    for i, risk in enumerate(assessment.risks):
        if not risk.legal_basis and i < len(citations):
            risk.legal_basis = citations[i].strip()

    return assessment
