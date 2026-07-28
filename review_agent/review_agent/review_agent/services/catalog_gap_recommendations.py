"""Actionable policy-library recommendations for IPC / playbook gaps (PCOV-4)."""

from __future__ import annotations

from document_core.schemas.taxonomy import normalize_categories

_CATEGORY_POLICY_HINTS: dict[str, str] = {
    "payment": "Finance / Payment Terms Policy",
    "procurement": "Procurement & Vendor Commercial Policy",
    "indemnity": "Indemnification & Hold Harmless Policy",
    "liability": "Limitation of Liability Policy",
    "insurance": "Insurance Requirements Policy",
    "ip": "Intellectual Property Policy",
    "confidentiality": "Confidentiality / NDA Policy",
    "privacy": "Data Protection & Privacy Policy",
    "data_subject_rights": "Data Protection & Privacy Policy",
    "data_retention": "Data Retention & Deletion Policy",
    "governing_law": "Legal / Governing Law Standards",
    "termination": "Termination & Exit Policy",
    "sla": "Service Level & Support Policy",
    "security": "Information Security Policy",
    "vendor_security": "Vendor Security Requirements",
    "incident_reporting": "Incident Response Policy",
    "breach_notification": "Breach Notification Policy",
    "business_continuity": "Business Continuity / Force Majeure Policy",
    "audit_rights": "Audit Rights Policy",
    "export_control": "Export Control & Sanctions Policy",
    "anti_bribery": "Anti-Bribery & Corruption Policy",
    "employment": "HR / Employment Policy",
    "taxes": "Tax & Withholding Policy",
}

_TITLE_POLICY_HINTS: tuple[tuple[str, str], ...] = (
    ("force majeure", "Business Continuity / Force Majeure Policy"),
    ("notice", "Legal Notices & Communications Policy"),
    ("subcontract", "Subcontracting & Supply Chain Policy"),
    ("warrant", "Warranty & Quality Policy"),
    ("tax", "Tax & Withholding Policy"),
)


def policy_recommendations_for_categories(
    categories: list[str],
    *,
    section_title: str = "",
    max_recommendations: int = 3,
) -> list[str]:
    """Map section categories (and title heuristics) to org policy additions."""
    recs: list[str] = []
    seen: set[str] = set()

    def _add(hint: str) -> None:
        if hint in seen:
            return
        seen.add(hint)
        recs.append(hint)

    for cat in normalize_categories(categories):
        hint = _CATEGORY_POLICY_HINTS.get(cat)
        if hint:
            _add(hint)
        if len(recs) >= max_recommendations:
            return recs[:max_recommendations]

    title_lower = (section_title or "").lower()
    for needle, hint in _TITLE_POLICY_HINTS:
        if needle in title_lower:
            _add(hint)
            if len(recs) >= max_recommendations:
                break

    return recs[:max_recommendations]


def format_policy_recommendation_suffix(recommendations: list[str]) -> str:
    """Append to IPC rationale when recommendations exist."""
    if not recommendations:
        return ""
    joined = "; ".join(recommendations)
    return f" Recommended policy additions: {joined}."
