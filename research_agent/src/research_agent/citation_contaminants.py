"""Shared citation contaminant markers for domain / guard / topic validation.

Single source of truth for sticky Court-Fees, finance/crypto, and agency
homepages that must not bleed across unrelated turns.
"""

from __future__ import annotations

# Contaminant case/title substrings blocked unless the query is finance/crypto/NBFC.
FINANCE_CRYPTO_BLOCKLIST: tuple[str, ...] = (
    "moneywise financial",
    "aps associated",
    "muthoot finance",
    "internet and mobile association",
    "iamai",
    "sebi v. terrascope",
    "sebi v terrascope",
    "terrascope ventures",
)

# Court-fee stickiness — allowed only for court-fee / stamp / valuation queries.
COURT_FEE_CONTAMINANTS: tuple[str, ...] = (
    "court-fees act",
    "court fees act",
    "delhi court fee",
    "delhi court-fees",
    "court fee amendment act 2012",
    "court fees amendment",
)

# Agency homepages that appear as sticky citations on civil matters.
AGENCY_CONTAMINANTS: tuple[str, ...] = (
    "cbi.gov.in",
    "nia.gov.in",
    "central bureau of investigation",
    "national investigation agency",
)

# RBI/Limitation sticky pairs confirmed in eval reuse across unrelated questions.
STUCK_DOCUMENT_CONTAMINANTS: tuple[str, ...] = (
    "limitation act 1963",
    "limitation act, 1963",
    "rbi notifications",
    "rbi notification",
)

# Markers → query-domain keywords that MAY retain them.
FOREIGN_MARKER_ALLOWLIST: list[tuple[tuple[str, ...], frozenset[str]]] = [
    (
        FINANCE_CRYPTO_BLOCKLIST,
        frozenset({"nbfc", "loan", "finance", "crypto", "recovery", "rbi", "arbitration"}),
    ),
    (
        AGENCY_CONTAMINANTS,
        frozenset({"criminal", "fir", "arrest", "prosecution", "cbi", "nia"}),
    ),
    (
        COURT_FEE_CONTAMINANTS,
        frozenset(
            {
                "court fee",
                "court-fees",
                "court fees",
                "stamp",
                "plaint",
                "valuation",
                "delhi court fee",
            }
        ),
    ),
    (
        STUCK_DOCUMENT_CONTAMINANTS,
        frozenset(
            {
                "limitation",
                "prescribed period",
                "barred by time",
                "rbi",
                "circular",
                "notification",
                "banking",
                "nbfc",
                "crypto",
            }
        ),
    ),
]

KNOWN_CROSS_TOPIC_CASES: tuple[str, ...] = (
    "manipal business solutions",
    "manipal business solutions pvt",
    "bhupesh bhayana",
    "kunal seth",
    "shreepad sarda",
    "g. narasimha rao",
    "kadapa committee",
)
