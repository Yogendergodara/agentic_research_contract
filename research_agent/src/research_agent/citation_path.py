"""Deterministic citation-path retrieval for cited statutory provisions.

When the user's query cites a specific provision ("Section 138 NI Act",
"Article 21"), retrieval must not depend on the LLM planner remembering to
look the bare-act text up. This module builds a small set of deterministic,
highest-priority search queries targeting the official text on
indiacode.nic.in plus, for provisions affected by the 2024 criminal-code
transition, the old↔new equivalence mapping.
"""

from __future__ import annotations

from research_agent.config import config as app_config
from research_agent.query_routing import parse_statute_reference

# Full statutory titles as they appear on indiacode.nic.in.
ACT_FULL_NAMES: dict[str, str] = {
    "bns": "Bharatiya Nyaya Sanhita, 2023",
    "bnss": "Bharatiya Nagarik Suraksha Sanhita, 2023",
    "bsa": "Bharatiya Sakshya Adhiniyam, 2023",
    "ipc": "Indian Penal Code, 1860",
    "crpc": "Code of Criminal Procedure, 1973",
    "cpc": "Code of Civil Procedure, 1908",
    "iea": "Indian Evidence Act, 1872",
    "dpdp": "Digital Personal Data Protection Act, 2023",
    "constitution": "Constitution of India",
    "arbitration_act": "Arbitration and Conciliation Act, 1996",
    "ni_act": "Negotiable Instruments Act, 1881",
    "contract_act": "Indian Contract Act, 1872",
    "companies_act": "Companies Act, 2013",
    "consumer_protection_act": "Consumer Protection Act, 2019",
    "it_act": "Information Technology Act, 2000",
    "mv_act": "Motor Vehicles Act, 1988",
    "tpa": "Transfer of Property Act, 1882",
    "hma": "Hindu Marriage Act, 1955",
    "specific_relief_act": "Specific Relief Act, 1963",
    "limitation_act": "Limitation Act, 1963",
    "income_tax_act": "Income Tax Act, 1961",
}

# 2024 criminal-code transition pairs, both directions.
_ERA_PAIR: dict[str, str] = {
    "ipc": "BNS",
    "crpc": "BNSS",
    "iea": "BSA",
    "bns": "IPC",
    "bnss": "CrPC",
    "bsa": "Indian Evidence Act",
}

_CODE_LABELS: dict[str, str] = {
    "ipc": "IPC",
    "crpc": "CrPC",
    "iea": "Indian Evidence Act",
    "bns": "BNS",
    "bnss": "BNSS",
    "bsa": "BSA",
}


def build_citation_path_queries(user_query: str, brief: str = "") -> list[str]:
    """Deterministic bare-act lookup queries for a cited provision, or []."""
    if not app_config.ENABLE_CITATION_PATH:
        return []
    ref = parse_statute_reference(user_query or "") or parse_statute_reference(brief or "")
    if not ref:
        return []
    code = ref.get("statute") or ""
    full = ACT_FULL_NAMES.get(code)
    if not full:
        # Unknown act (or bare "section N" with no recognizable act) — a junk
        # site: query would waste a search slot; leave it to the planner.
        return []
    num = ref.get("section") or ""
    label = "Article" if ref.get("provision") == "article" else "Section"

    queries = [f'site:indiacode.nic.in "{full}" {label.lower()} {num}']
    era = _ERA_PAIR.get(code)
    if era:
        queries.append(f"{_CODE_LABELS[code]} {label} {num} {era} equivalent section")
    queries.append(f'"{full}" "{label} {num}"')
    return queries[:3]
