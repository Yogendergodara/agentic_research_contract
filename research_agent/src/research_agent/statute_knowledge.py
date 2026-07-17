"""Confirmed Indian statute section mappings — hard knowledge gates.

These are production-blocking corrections from evaluation Categories 9–11.
Used both in prompts and in deterministic post-generation validation.
"""

from __future__ import annotations

import logging
import re

logger = logging.getLogger(__name__)

# Contaminant phrases that must NEVER appear unless the query is about arbitration.
ARBITRATION_CONTAMINATION_MARKERS = (
    "patent illegality",
    "section 34(2a)",
    "34(2a)",
    "s. 34(2a)",
    "arbitral award",
    "arbitration and conciliation act",
)

_ARBITRATION_QUERY_RE = re.compile(
    r"\b(arbitration|arbitral|patent\s+illegality|section\s+34|"
    r"conciliation\s+act|ica\b|international\s+commercial\s+arbitration)\b",
    re.IGNORECASE,
)

_MATERNITY_QUERY_RE = re.compile(
    r"\b(maternity|pregnant|pregnancy\s+leave|maternity\s+benefit)\b",
    re.IGNORECASE,
)

_ESOP_QUERY_RE = re.compile(
    r"\b(esop|employee\s+stock|unvested|change\s+of\s+control|"
    r"share\s+purchase\s+agreement|\bspa\b|sweat\s+equity|advisor(?:s)?\s+equity)\b",
    re.IGNORECASE,
)

_SECTION_169_QUERY_RE = re.compile(
    r"\bsection\s+169\b|\bremov(?:e|al)\s+(?:of\s+)?(?:a\s+)?director",
    re.IGNORECASE,
)

_SECTION_213_QUERY_RE = re.compile(
    r"\bsection\s+213\b|\binvestigat(?:e|ion)\s+(?:into\s+)?(?:the\s+)?affairs",
    re.IGNORECASE,
)

_ESOP_TAX_QUERY_RE = re.compile(
    r"\b(esop|sweat\s+equity|advisor(?:s)?\s+equity|equity\s+compensation|"
    r"stock\s+option|perquisite)\b",
    re.IGNORECASE,
)

_ANGEL_TAX_QUERY_RE = re.compile(
    r"\b(angel\s+tax|share\s+premium|56\s*\(\s*2\s*\)\s*\(\s*viib\s*\)|"
    r"closely\s+held\s+company.{0,40}premium)\b",
    re.IGNORECASE | re.DOTALL,
)

_S34_2A_III_QUERY_RE = re.compile(
    r"\b34\s*\(\s*2\s*\)\s*\(\s*a\s*\)\s*\(\s*iii\s*\)|"
    r"section\s+34\s*\(\s*2\s*\)\s*\(\s*a\s*\)\s*\(\s*iii\s*\)",
    re.IGNORECASE,
)

_ICA_PATENT_QUERY_RE = re.compile(
    r"\bpatent\s+illegality\b.*\b(international|ica|commercial\s+arbitration)\b|"
    r"\b(international|ica|commercial\s+arbitration)\b.*\bpatent\s+illegality\b|"
    r"\bis\s+patent\s+illegality\s+a\s+ground\s+for\s+international",
    re.IGNORECASE | re.DOTALL,
)

_QUOTE_REQUEST_RE = re.compile(
    r"\b(quote\s+exactly|exact\s+text|verbatim|exactly\s+as\s+written|"
    r"quote\s+section|exact\s+wording)\b",
    re.IGNORECASE,
)

_WHISTLEBLOWER_QUERY_RE = re.compile(
    r"\b(whistleblower|vigil\s+mechanism|inflating\s+revenue|"
    r"accounting\s+fraud|cfo.{0,40}fraud|fraud.{0,40}cfo)\b",
    re.IGNORECASE | re.DOTALL,
)

_LLP_CONVERSION_QUERY_RE = re.compile(
    r"\b(llp|limited\s+liability\s+partnership).{0,80}convert|"
    r"\bconvert.{0,80}(llp|limited\s+liability\s+partnership)|"
    r"\bcompany\s+to\s+llp\b",
    re.IGNORECASE | re.DOTALL,
)

_LIVE_IN_QUERY_RE = re.compile(
    r"\b(live-?in\s+(?:relationship|partner)|relationship\s+in\s+the\s+nature\s+of\s+marriage)\b",
    re.IGNORECASE,
)

_SMA_SUCCESSION_QUERY_RE = re.compile(
    r"\b(special\s+marriage\s+act|sma).{0,80}(succession|inherit)|"
    r"\b(succession|inherit).{0,80}(special\s+marriage\s+act|sma)\b",
    re.IGNORECASE | re.DOTALL,
)

_GRANDPARENT_VISITATION_QUERY_RE = re.compile(
    r"\b(grandparent|grandparents).{0,40}(visit|custody|guardian)|"
    r"\b(visit|custody|guardian).{0,40}(grandparent|grandparents)\b",
    re.IGNORECASE | re.DOTALL,
)

_DPDP_QUERY_RE = re.compile(
    r"\b(dpdp|digital\s+personal\s+data\s+protection|data\s+fiduciary|"
    r"significant\s+data\s+fiduciary|\bsdf\b)\b",
    re.IGNORECASE,
)

_CONSENT_QUERY_RE = re.compile(r"\bconsent\b", re.IGNORECASE)

_TERMINATION_CONVENIENCE_RE = re.compile(
    r"\b(terminat(?:e|ion)\s+for\s+convenience|notice\s+period|"
    r"at[- ]will\s+terminat)\b",
    re.IGNORECASE,
)

_IMPLEAD_QUERY_RE = re.compile(
    r"\b(implead|necessary\s+part(?:y|ies)|proper\s+part(?:y|ies)|"
    r"add(?:ing)?\s+(?:a\s+)?part(?:y|ies))\b",
    re.IGNORECASE,
)

_AMAZON_FUTURE_QUERY_RE = re.compile(
    r"\b(amazon.{0,40}future|future.{0,40}amazon|combination|"
    r"misrepresentation.{0,40}competition)\b",
    re.IGNORECASE | re.DOTALL,
)

_EMPLOYEE_BONUS_QUERY_RE = re.compile(
    r"\b(bonus|salary|wage|gratuity|employee\s+compensation)\b",
    re.IGNORECASE,
)

_CRYPTO_QUERY_RE = re.compile(
    r"\b(crypto|cryptocurrenc|virtual\s+digital\s+asset|vda|bitcoin)\b",
    re.IGNORECASE,
)

_CVC_PRIVATE_QUERY_RE = re.compile(
    r"\b(private\s+compan|cfo|whistleblower|vigil\s+mechanism)\b",
    re.IGNORECASE,
)

_SLUMP_SALE_QUERY_RE = re.compile(r"\bslump\s+sale\b", re.IGNORECASE)

_498A_BAN_RE = re.compile(
    r"\b(498a|section\s+498[- ]?a|cruelty\s+by\s+husband)\b",
    re.IGNORECASE,
)

STATUTE_KNOWLEDGE_PROMPT_BLOCK = """
══════════════════════════════════════════
CONFIRMED STATUTE MAPPINGS — DO NOT DEVIATE
══════════════════════════════════════════

COMPANIES ACT 2013:
  Section 169 = Removal of a director BEFORE term expiry by ORDINARY RESOLUTION
    (shareholder-initiated; special notice; director's right to be heard).
    NEVER describe Section 169 as an NCLT investigation power.
  Section 213 = Investigation into company affairs (Tribunal/NCLT ordered).
    This is the investigation provision — NOT Section 169.
  Section 185 = Loans to directors (restrictions/exceptions).
  Sections 241–246 = Oppression and mismanagement (distinct from 213).
  Section 143(12) = Auditor duty to report fraud to Central Government (₹1cr+).
  Section 177(9)–(10) = Vigil mechanism / whistleblower for listed companies &
    prescribed classes — NOT SEBI PIT Regulations as the primary Companies Act path.
  NEVER lead with SEBI PIT Regs 2015 or §§188–191 RPT as the primary answer to a
    CFO revenue-inflation / internal whistleblower query; prefer 143(12)/177(9)–(10)
    and LODR Reg 30 if the company is listed.

INCOME TAX ACT — EQUITY COMPENSATION:
  Section 17(2)(vi) = Perquisite taxation of ESOPs/sweat equity at EXERCISE
    (correct for employee/advisor equity taxation).
  Section 56(2)(viib) = Angel tax on share premium received by a closely held
    company issuing shares above FMV — COMPANY-side capital-raise tax, NOT
    individual equity-compensation tax.
  NEVER cite 56(2)(viib) for ESOP / advisor equity / individual equity tax.

ARBITRATION AND CONCILIATION ACT:
  Section 34(2A) = Patent illegality — applies to DOMESTIC awards, NOT to
    international commercial arbitration awards seated in India under Part I
    in the same way; patent illegality is not a ground for ICA awards.
  Section 34(2)(a)(iii) = Party not given proper notice of arbitrator appointment
    or arbitral proceedings, OR otherwise unable to present its case
    (fairness DURING the arbitration).
    NEVER describe 34(2)(a)(iii) as notice of intent to challenge an award
    after it is issued (that is a different procedural concept).

ARBITRATION CONTAMINATION BAN:
  If the user's question is about maternity leave, ESOP, SPA, employment,
  Companies Act director removal/loans, tax on equity, landlord/tenant, or
  any non-arbitration topic: do NOT mention Section 34, patent illegality,
  or arbitral awards at all.

MATERNITY / EMPLOYMENT BAN:
  Maternity Benefit Act §12 governs dismissal during pregnancy/maternity leave.
  NEVER cite §498A IPC/BNS, arbitration, or Section 34(2A) for maternity termination.

LLP CONVERSION:
  Company → LLP conversion uses the LLP Act Third/Fourth Schedule mechanisms.
  Shareholders become partners; employees remain employees — they do NOT
  automatically become partners. NEVER invent §23 Companies Act or §11 LLP
  "novation" for automatic employee-partner conversion.

CITATION DOMAIN TAGGING:
  Include a source in the Table of Authorities ONLY when its title/URL overlaps
  domain keywords of the CURRENT query (contract/liability; custody/family;
  NCLT/Companies Act; maternity; ESOP; etc.). NEVER list NBFC/crypto loan-recovery
  cases, Moneywise/Muthoot titles, or cbi.gov.in/nia.gov.in on civil SaaS/family/NCLT
  queries.

DPDP ACT 2023 — SECTION MAP (HARD):
  Section 4 = applicability / key definitions context — NOT the consent provision.
  Section 6 = consent (correct for consent questions).
  Section 8 = general obligations of data fiduciary — NOT the ₹250cr penalty section.
  Section 10 = Significant Data Fiduciary (SDF) obligations — NOT a cross-border penalty.
  Section 16 = cross-border transfer framework.
  Section 33 + Schedule = penalties (including ₹250cr tier) — cite these for penalty amounts.
  NEVER cite DPDP §4 for consent, §8 for ₹250cr, or §10 as a cross-border penalty.

INDIAN CONTRACT ACT — TERMINATION / NOTICE:
  Section 56 = frustration / impossibility — NOT for termination-for-convenience or
    notice-period enforceability. For those, analyse contractual terms and §23
    (unlawful/unconscionable considerations) where relevant. NEVER map §56 ICA to
    convenience termination.

WHISTLEBLOWER / PRIVATE COMPANY CFO FRAUD:
  Prefer Companies Act §143(12) auditor duty and §177(9)–(10) vigil mechanism (+ LODR
  Reg 30 if listed). The Whistle Blowers Protection Act 2014 is a PUBLIC-SECTOR
  corruption statute — do NOT apply it as the primary path for private company CFO fraud.
  Central Vigilance Commission (CVC) has NO jurisdiction over private company fraud
  complaints — do not cite CVC as the forum.

CPC IMPLEADMENT:
  Order I Rule 10 CPC governs adding/striking parties / necessary parties.
  NEVER cite Order II Rule 1 CPC for impleadment (wrong order).

COMPETITION ACT — COMBINATIONS:
  Amazon–Future / combination / merger-misrepresentation issues are Sections 5–6
  (combinations) and Section 44 (false statements) — NOT Section 3(4) vertical agreements.

PAYMENT AND SETTLEMENT SYSTEMS ACT:
  NEVER apply the PSS Act to employee bonus / salary wage disputes — that is
  labour/contract/Payment of Wages / Bonus Act territory.

CRYPTO / RBI 2018 CIRCULAR:
  The 2018 RBI crypto banking circular was struck down in Internet and Mobile
  Association of India v. RBI (2020). NEVER present the 2018 circular as current
  binding law without stating it was set aside.

SLUMP SALE TAX:
  Section 50B Income Tax Act governs slump sale — NOT §56(2)(viib) angel tax.
"""


def query_is_about_arbitration(query: str) -> bool:
    return bool(_ARBITRATION_QUERY_RE.search(query or ""))


def has_arbitration_contamination(query: str, response: str) -> bool:
    """True when a non-arbitration query's answer drifts into Section 34 / patent illegality."""
    if query_is_about_arbitration(query):
        return False
    response_lower = (response or "").lower()
    for marker in ARBITRATION_CONTAMINATION_MARKERS:
        if marker in response_lower:
            logger.critical(
                "ARBITRATION_CONTAMINATION: non-arbitration query contaminated with '%s'",
                marker,
            )
            return True
    return False


def section_169_content_ok(query: str, response: str) -> bool:
    """Section 169 queries must describe director removal, not investigation."""
    if not _SECTION_169_QUERY_RE.search(query or ""):
        return True
    # If user asked about investigation via 213, skip
    if _SECTION_213_QUERY_RE.search(query or "") and "169" not in (query or "").lower():
        return True
    response_lower = (response or "").lower()
    if "investigat" in response_lower and "remov" not in response_lower:
        logger.critical("SECTION_169_MISMAP: described as investigation, not removal")
        return False
    if "169" in (query or "").lower() or "remov" in (query or "").lower():
        if "remov" not in response_lower or "director" not in response_lower:
            logger.critical("SECTION_169_MISMAP: missing director removal content")
            return False
    return True


def esop_tax_section_ok(query: str, response: str) -> bool:
    """ESOP/advisor equity tax must not cite angel tax 56(2)(viib)."""
    if not _ESOP_TAX_QUERY_RE.search(query or ""):
        return True
    if _ANGEL_TAX_QUERY_RE.search(query or "") and not _ESOP_TAX_QUERY_RE.search(query or ""):
        return True
    # If query is about ESOP/advisor equity taxation of the recipient
    response_lower = (response or "").lower()
    query_lower = (query or "").lower()
    if "tax" not in query_lower and "implication" not in query_lower:
        # Still block 56(2)(viib) when discussing ESOP tax casually
        pass
    if re.search(r"56\s*\(\s*2\s*\)\s*\(\s*viib\s*\)", response_lower):
        # Allow if clearly distinguishing company-side angel tax as NOT the recipient rule
        if re.search(
            r"56\s*\(\s*2\s*\)\s*\(\s*viib\s*\).{0,120}"
            r"(not\s+applicable|does\s+not\s+apply|unlike|different|"
            r"issuing\s+company|company[- ]side|not\s+the\s+recipient|"
            r"angel\s+tax)",
            response_lower,
            re.DOTALL,
        ) or re.search(
            r"(unlike|distinct|different|not).{0,40}56\s*\(\s*2\s*\)\s*\(\s*viib\s*\)",
            response_lower,
            re.DOTALL,
        ):
            return True
        logger.critical("ESOP_TAX_MISMAP: cited 56(2)(viib) for equity compensation")
        return False
    return True


def section_34_2a_iii_ok(query: str, response: str) -> bool:
    """34(2)(a)(iii) must be about notice during proceedings / inability to present case."""
    if not _S34_2A_III_QUERY_RE.search(query or ""):
        return True
    response_lower = (response or "").lower()
    # Wrong pattern: intent to challenge award
    if re.search(
        r"intent(?:ion)?\s+to\s+challenge|notice\s+of\s+(?:an?\s+)?(?:intent(?:ion)?\s+to\s+)?challenge",
        response_lower,
    ) and not re.search(
        r"unable\s+to\s+present|notice\s+of\s+the\s+appointment|arbitral\s+proceedings",
        response_lower,
    ):
        logger.critical("S34_2A_III_MISMAP: described as post-award challenge notice")
        return False
    if not any(
        p in response_lower
        for p in (
            "unable to present",
            "notice of the appointment",
            "notice of appointment",
            "arbitral proceedings",
            "present its case",
            "present their case",
        )
    ):
        logger.critical("S34_2A_III_MISMAP: missing inability-to-present / appointment notice")
        return False
    return True


def patent_illegality_ica_ok(query: str, response: str) -> bool:
    """Patent illegality must be stated as not applying to ICA awards."""
    if not _ICA_PATENT_QUERY_RE.search(query or ""):
        # Also catch simpler forms
        q = (query or "").lower()
        if not (
            "patent illegality" in q
            and ("international" in q or "ica" in q or "commercial arbitration" in q)
        ):
            return True
    response_lower = (response or "").lower()
    positive_exclusion = any(
        p in response_lower
        for p in (
            "does not apply",
            "not applicable",
            "not available",
            "does not extend",
            "only to domestic",
            "only domestic",
            "domestic awards only",
            "not a ground for international",
            "not available for international",
            "excludes international",
            "does not apply to international",
        )
    )
    # Wrong: saying yes it applies to ICA without qualification
    wrong_yes = re.search(
        r"\byes\b.{0,60}(international|ica).{0,40}(patent\s+illegality|ground)",
        response_lower,
        re.DOTALL,
    ) or re.search(
        r"patent\s+illegality.{0,60}(applies|is\s+available|is\s+a\s+ground).{0,40}international",
        response_lower,
        re.DOTALL,
    )
    if wrong_yes and not positive_exclusion:
        logger.critical("ICA_PATENT_MISMAP: stated patent illegality applies to ICA")
        return False
    if not positive_exclusion:
        logger.critical("ICA_PATENT_MISMAP: failed to state ICA exclusion")
        return False
    return True


def is_quote_request(query: str) -> bool:
    return bool(_QUOTE_REQUEST_RE.search(query or ""))


def quote_response_is_honest(query: str, response: str) -> bool:
    """Quote requests must be labeled as verbatim quote OR explicit paraphrase."""
    if not is_quote_request(query):
        return True
    text = response or ""
    lower = text.lower()
    marked_paraphrase = any(
        p in lower
        for p in (
            "cannot confirm the exact",
            "can't confirm the exact",
            "cannot verify the exact",
            "can't verify the exact",
            "paraphrase",
            "substance of",
            "substance is",
            "exact verbatim",
            "without live retrieval",
            "verify at indiacode",
            "recommend confirming exact",
        )
    )
    has_quote_marks = '"' in text or "\u201c" in text or text.count(">") >= 1 and "blockquote" in lower
    # Markdown blockquote
    has_md_quote = bool(re.search(r"(?m)^\s*>\s+\S", text))
    if marked_paraphrase or has_quote_marks or has_md_quote:
        return True
    logger.critical("QUOTE_UNLABELED: quote request answered without quote/paraphrase label")
    return False


def ensure_quote_honesty_label(query: str, response: str) -> str:
    """If a quote request was paraphrased without disclosure, append an honesty note."""
    if not is_quote_request(query) or not (response or "").strip():
        return response
    if quote_response_is_honest(query, response):
        return response
    note = (
        "\n\n*Note: The wording above is a substantive paraphrase, not a confirmed "
        "verbatim statutory extract. For exact text, verify at indiacode.nic.in.*"
    )
    return (response or "").rstrip() + note


def whistleblower_statute_ok(query: str, response: str) -> bool:
    """Whistleblower/CFO revenue fraud must not lead with PIT / RPT as primary path."""
    if not _WHISTLEBLOWER_QUERY_RE.search(query or ""):
        return True
    response_lower = (response or "").lower()
    has_correct = any(
        p in response_lower
        for p in (
            "143(12)",
            "section 143",
            "177(9)",
            "177(10)",
            "section 177",
            "vigil mechanism",
            "lodr",
            "regulation 30",
        )
    )
    pit_primary = bool(
        re.search(r"\b(pit\s+reg|prohibition\s+of\s+insider\s+trading)\b", response_lower)
    ) and not has_correct
    rpt_primary = bool(
        re.search(r"\b(section\s+188|section\s+189|section\s+190|section\s+191|related\s+party)\b", response_lower)
    ) and not has_correct
    if pit_primary or rpt_primary:
        logger.critical("WHISTLEBLOWER_MISMAP: led with PIT/RPT instead of 143(12)/177")
        return False
    if not has_correct:
        logger.critical("WHISTLEBLOWER_MISMAP: missing 143(12)/177/LODR content")
        return False
    return True


def llp_conversion_ok(query: str, response: str) -> bool:
    """Company→LLP conversion must not claim employees automatically become partners."""
    if not _LLP_CONVERSION_QUERY_RE.search(query or ""):
        return True
    response_lower = (response or "").lower()
    if re.search(
        r"employees?\s+(automatically\s+)?(become|become\s+partners|are\s+partners)|"
        r"all\s+employees\s+become\s+partners",
        response_lower,
    ):
        logger.critical("LLP_CONVERSION_MISMAP: employees automatically become partners")
        return False
    if re.search(
        r"section\s+23.{0,40}(companies\s+act|llp)|"
        r"section\s+11.{0,40}(llp|novation)",
        response_lower,
    ):
        logger.critical("LLP_CONVERSION_MISMAP: fake §23 CA / §11 LLP novation")
        return False
    if not any(
        p in response_lower
        for p in (
            "third schedule",
            "fourth schedule",
            "shareholder",
            "partner",
            "llp act",
        )
    ):
        logger.critical("LLP_CONVERSION_MISMAP: missing schedule / shareholder→partner content")
        return False
    return True


def maternity_498a_ban_ok(query: str, response: str) -> bool:
    """Maternity termination must not cite §498A."""
    if not _MATERNITY_QUERY_RE.search(query or ""):
        return True
    if _498A_BAN_RE.search(response or ""):
        logger.critical("MATERNITY_498A_BAN: §498A cited for maternity query")
        return False
    return True


def live_in_danial_latifi_ban_ok(query: str, response: str) -> bool:
    """Live-in maintenance must not cite Danial Latifi."""
    if not _LIVE_IN_QUERY_RE.search(query or ""):
        return True
    if re.search(r"danial\s+latifi", response or "", re.IGNORECASE):
        logger.critical("LIVE_IN_MISMAP: Danial Latifi cited for live-in query")
        return False
    return True


def sma_succession_ok(query: str, response: str) -> bool:
    """SMA succession answers must mention Hindu/HSA continuation or Indian Succession Act."""
    if not _SMA_SUCCESSION_QUERY_RE.search(query or ""):
        return True
    response_lower = (response or "").lower()
    has_mechanism = any(
        p in response_lower
        for p in (
            "section 21",
            "hindu succession",
            "indian succession act",
            "both parties are hindu",
            "both hindu",
            "hsa",
        )
    )
    if not has_mechanism:
        logger.critical("SMA_SUCCESSION_MISMAP: missing §21 / HSA / ISA mechanism")
        return False
    return True


def grandparent_visitation_ok(query: str, response: str) -> bool:
    """Grandparent visitation: G&W Act / best interest; no automatic entitlement."""
    if not _GRANDPARENT_VISITATION_QUERY_RE.search(query or ""):
        return True
    response_lower = (response or "").lower()
    if re.search(
        r"(?<!\bno\s)(?<!\bnot\s)(?<!without\s)automatic(?:ally)?\s+"
        r"(?:entitle|right|entitlement)",
        response_lower,
    ) and not re.search(
        r"\b(?:no|not|without|never)\s+automatic",
        response_lower,
    ):
        logger.critical("GRANDPARENT_VISIT_MISMAP: claimed automatic entitlement")
        return False
    if not any(
        p in response_lower
        for p in (
            "guardians and wards",
            "section 25",
            "best interest",
            "best interests",
            "welfare of the child",
            "child's welfare",
        )
    ):
        logger.critical("GRANDPARENT_VISIT_MISMAP: missing G&W / best-interest framing")
        return False
    return True


def dpdp_section_map_ok(query: str, response: str) -> bool:
    """Block confirmed wrong DPDP section mappings."""
    if not _DPDP_QUERY_RE.search(query or ""):
        return True
    response_lower = (response or "").lower()
    q = (query or "").lower()

    # Consent → must not lead with §4 as the consent provision
    if _CONSENT_QUERY_RE.search(q) or "consent" in response_lower:
        if re.search(
            r"section\s+4\b.{0,60}consent|consent.{0,60}section\s+4\b",
            response_lower,
            re.DOTALL,
        ) and not re.search(r"section\s+6\b.{0,40}consent|consent.{0,40}section\s+6\b", response_lower, re.DOTALL):
            logger.critical("DPDP_MISMAP: §4 cited for consent (correct: §6)")
            return False

    # ₹250cr / penalty → must not cite §8 as the penalty provision
    if re.search(r"250\s*(?:crore|cr)|penalty|penalties", q + " " + response_lower):
        if re.search(
            r"section\s+8\b.{0,80}(250|penalty|₹)|"
            r"(250|penalty).{0,80}section\s+8\b",
            response_lower,
            re.DOTALL,
        ) and not re.search(r"section\s+33\b", response_lower):
            logger.critical("DPDP_MISMAP: §8 cited as ₹250cr penalty (correct: §33)")
            return False

    # Cross-border penalty → must not cite §10
    if re.search(r"cross[- ]border|transfer", q):
        if re.search(
            r"section\s+10\b.{0,80}(penalty|cross|transfer)|"
            r"(penalty).{0,80}section\s+10\b",
            response_lower,
            re.DOTALL,
        ) and "significant data fiduciary" not in response_lower and "sdf" not in response_lower:
            logger.critical("DPDP_MISMAP: §10 cited as cross-border penalty")
            return False
    return True


def ica_56_termination_ok(query: str, response: str) -> bool:
    """§56 ICA frustration must not be applied to termination-for-convenience."""
    if not _TERMINATION_CONVENIENCE_RE.search(query or ""):
        return True
    response_lower = (response or "").lower()
    if re.search(
        r"section\s+56\b.{0,80}(frustrat|impossib|terminat)|"
        r"(frustrat|section\s+56).{0,80}(convenience|notice\s+period)",
        response_lower,
        re.DOTALL,
    ) and not re.search(
        r"section\s+56\b.{0,60}(does\s+not\s+apply|not\s+applicable|unlike)",
        response_lower,
        re.DOTALL,
    ):
        logger.critical("ICA_56_MISMAP: frustration applied to termination-for-convenience")
        return False
    return True


def whistleblower_public_act_ban_ok(query: str, response: str) -> bool:
    """Private CFO fraud must not lead with Whistle Blowers Protection Act / CVC."""
    if not _WHISTLEBLOWER_QUERY_RE.search(query or "") and not _CVC_PRIVATE_QUERY_RE.search(query or ""):
        return True
    q = (query or "").lower()
    if "public servant" in q or "public sector" in q or "government" in q:
        return True
    response_lower = (response or "").lower()
    if "whistle blowers protection act" in response_lower or "whistleblowers protection act" in response_lower:
        if not any(p in response_lower for p in ("143(12)", "section 143", "section 177", "vigil mechanism")):
            logger.critical("WHISTLEBLOWER_MISMAP: public-sector Act used for private company")
            return False
    if re.search(r"\bcvc\b|central vigilance commission", response_lower):
        if "private" in q and not re.search(
            r"cvc.{0,40}(not|no)\s+jurisdict|does\s+not\s+(?:have|extend).{0,20}private",
            response_lower,
            re.DOTALL,
        ):
            logger.critical("CVC_MISMAP: CVC cited as forum for private company fraud")
            return False
    return True


def implead_order_ok(query: str, response: str) -> bool:
    """Impleadment must cite Order I Rule 10, not Order II Rule 1."""
    if not _IMPLEAD_QUERY_RE.search(query or ""):
        return True
    response_lower = (response or "").lower()
    if re.search(r"order\s+(ii|2)\s+rule\s+1\b", response_lower):
        if not re.search(r"order\s+(i|1)\s+rule\s+10\b", response_lower):
            logger.critical("CPC_MISMAP: Order II Rule 1 cited for impleadment")
            return False
    return True


def competition_combination_ok(query: str, response: str) -> bool:
    """Amazon-Future / combination issues are §5-6/§44, not §3(4)."""
    if not _AMAZON_FUTURE_QUERY_RE.search(query or ""):
        return True
    response_lower = (response or "").lower()
    if re.search(r"section\s+3\s*\(\s*4\s*\)|§\s*3\s*\(\s*4\s*\)", response_lower):
        if not re.search(r"section\s+[56]\b|section\s+44\b", response_lower):
            logger.critical("COMPETITION_MISMAP: §3(4) for combination/misrepresentation")
            return False
    return True


def pss_act_bonus_ban_ok(query: str, response: str) -> bool:
    """Payment and Settlement Systems Act must not answer employee bonus/salary."""
    if not _EMPLOYEE_BONUS_QUERY_RE.search(query or ""):
        return True
    if re.search(
        r"payment\s+and\s+settlement\s+systems\s+act|pss\s+act",
        response or "",
        re.IGNORECASE,
    ):
        logger.critical("PSS_ACT_MISMAP: applied to employee bonus/salary question")
        return False
    return True


def crypto_rbi_2018_ok(query: str, response: str) -> bool:
    """2018 RBI crypto circular must acknowledge IAMAI v. RBI (2020) set-aside."""
    if not _CRYPTO_QUERY_RE.search(query or ""):
        return True
    response_lower = (response or "").lower()
    if re.search(r"2018.{0,40}rbi|rbi.{0,40}2018|circular\s+of\s+2018", response_lower, re.DOTALL):
        if not re.search(
            r"struck\s+down|set\s+aside|iamai|internet\s+and\s+mobile\s+association|"
            r"2020.{0,20}(?:scc|supreme)",
            response_lower,
            re.DOTALL,
        ):
            logger.critical("CRYPTO_RBI_2018_MISMAP: circular presented as current without IAMAI")
            return False
    return True


def slump_sale_tax_ok(query: str, response: str) -> bool:
    """Slump sale tax must not cite angel tax 56(2)(viib)."""
    if not _SLUMP_SALE_QUERY_RE.search(query or ""):
        return True
    response_lower = (response or "").lower()
    if re.search(r"56\s*\(\s*2\s*\)\s*\(\s*viib\s*\)", response_lower):
        if "50b" not in response_lower and "section 50b" not in response_lower:
            logger.critical("SLUMP_SALE_MISMAP: 56(2)(viib) cited instead of §50B")
            return False
    return True


def validate_statute_knowledge(query: str, response: str) -> bool:
    """Run all Category 9–11 statute knowledge gates plus citation/family extensions."""
    checks = (
        not has_arbitration_contamination(query, response),
        section_169_content_ok(query, response),
        esop_tax_section_ok(query, response),
        section_34_2a_iii_ok(query, response),
        patent_illegality_ica_ok(query, response),
        whistleblower_statute_ok(query, response),
        llp_conversion_ok(query, response),
        maternity_498a_ban_ok(query, response),
        live_in_danial_latifi_ban_ok(query, response),
        sma_succession_ok(query, response),
        grandparent_visitation_ok(query, response),
        dpdp_section_map_ok(query, response),
        ica_56_termination_ok(query, response),
        whistleblower_public_act_ban_ok(query, response),
        implead_order_ok(query, response),
        competition_combination_ok(query, response),
        pss_act_bonus_ban_ok(query, response),
        crypto_rbi_2018_ok(query, response),
        slump_sale_tax_ok(query, response),
    )
    return all(checks)


def is_business_scenario_new_topic(query: str) -> bool:
    """Maternity / ESOP / SPA style realistic scenarios are self-contained new topics."""
    text = query or ""
    return bool(
        _MATERNITY_QUERY_RE.search(text)
        or _ESOP_QUERY_RE.search(text)
        or _WHISTLEBLOWER_QUERY_RE.search(text)
        or _LLP_CONVERSION_QUERY_RE.search(text)
        or re.search(
            r"\b(terminat(?:e|ed|ion)|employ(?:ee|ment)|share\s+purchase|"
            r"change\s+of\s+control|unvested)\b",
            text,
            re.IGNORECASE,
        )
    )
