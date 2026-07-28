"""Shared ingest keyword registry (Phase A A4 / IDX-3).

Single source of truth for policy ingest keyword/regex maps.
Contract-side section_category_lexical keeps its own maps (different job).
"""

from __future__ import annotations

import hashlib
import json

KEYWORD_REGISTRY_VERSION = "1.1"

BOUNDARY_TOKENS = frozenset({"sla", "ip", "hr", "ai", "dr", "mss", "aml"})

# Regex patterns checked before plain phrases (more specific first).
CATEGORY_REGEX: tuple[tuple[str, str], ...] = (
    (r"modern slavery", "modern_slavery"),
    (r"forced labor|forced labour", "forced_labor"),
    (r"human rights", "human_rights"),
    (r"\bsla\b|service level agreement", "sla"),
    (r"uptime|availability|service credit|response time|severity", "sla"),
    (
        r"\binformation security\b|\bcybersecurity\b|\bsecurity control\b|"
        r"\bdata security\b",
        "security",
    ),
    (r"\bunauthorized access\b|\bcryptomining\b|\bcrypto[\s-]?mining\b", "access_control"),
    (r"\bmalware\b|\bvirus\b|\bhacking\b|\bprohibited activ", "access_control"),
    (r"\bdmca\b|copyright infringement|circumvent.{0,40}copyright", "ip"),
    (r"\bsecurity incident\b|\bincident report", "incident_reporting"),
    (r"secure delet|secure destruction|irreversibly delet", "secure_deletion"),
    (r"legal hold|litigation hold", "legal_hold"),
    (r"data subject rights|data principal|\bgdpr\b|\bdpdpa\b", "data_subject_rights"),
    (r"incident response|incident report|security incident", "incident_reporting"),
    (r"breach notif|notify.*breach", "breach_notification"),
    (r"trademark|logo usage|logo/trademark", "trademark"),
    (r"anti.?brib|\bfcpa\b|kickback", "anti_bribery"),
    (r"\baml\b|money laundering", "aml"),
    (r"audit rights|inspect records|soc\s*2|soc report", "compliance"),
    (r"damages cap|consequential damages|aggregate liability", "liability"),
    (r"change of control|suspension of services", "termination"),
)

CATEGORY_PHRASES: tuple[tuple[str, str], ...] = (
    ("code of conduct", "compliance"),
    ("code-of-conduct", "compliance"),
    ("limitation of liability", "liability"),
    ("limitation_of_liability", "liability"),
    ("confidential information", "confidentiality"),
    ("non-disclosure", "confidentiality"),
    ("non disclosure", "confidentiality"),
    ("indemnification", "indemnity"),
    ("indemnify", "indemnity"),
    ("hold harmless", "indemnity"),
    ("data protection", "privacy"),
    ("data retention", "data_retention"),
    ("governing law", "governing_law"),
    ("intellectual property", "ip"),
    ("termination", "termination"),
    ("confidentiality", "confidentiality"),
    ("confidential", "confidentiality"),
    ("liability", "liability"),
    ("indemnity", "indemnity"),
    ("privacy", "privacy"),
    ("insurance", "insurance"),
    ("payment", "payment"),
    ("procurement", "procurement"),
    ("employment", "employment"),
    ("compliance", "compliance"),
    ("conduct", "compliance"),
    ("logo guidelines", "trademark"),
    ("logo usage", "trademark"),
    ("acceptable use", "access_control"),
    ("prohibited use", "access_control"),
    ("misuse of", "access_control"),
    ("dmca", "ip"),
    ("malware", "access_control"),
    ("unauthorized access", "access_control"),
    ("harassment", "access_control"),
    ("spam", "access_control"),
    ("machine learning", "ai_usage"),
    ("generative ai", "ai_usage"),
    # A4 commercial expansions (Phase A plan term table)
    ("fees", "payment"),
    ("charges", "payment"),
    ("taxes", "payment"),
    ("purchase order", "payment"),
    ("milestone", "payment"),
    ("refund", "payment"),
    ("setoff", "payment"),
    ("set-off", "payment"),
    ("service credit", "sla"),
    ("response time", "sla"),
    ("renewal", "termination"),
    ("suspension", "termination"),
)


def keyword_registry_hash() -> str:
    payload = {
        "version": KEYWORD_REGISTRY_VERSION,
        "regex": list(CATEGORY_REGEX),
        "phrases": list(CATEGORY_PHRASES),
    }
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()
