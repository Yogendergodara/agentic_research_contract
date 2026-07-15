"""Supreme Court Principle Synthesis — Problem 8.

When no Supreme Court judgment exists on the EXACT legal issue, this module
enables the research system to:

  1. Detect the gap (no direct SC authority found).
  2. Identify GOVERNING SC principles from related, broader jurisprudence.
  3. Produce a synthesis brief/guidance so the writer can reason from
     first principles rather than stopping or hallucinating.

Examples of governing-principle synthesis:
  - No SC judgment on crypto-specific bail → use anticipatory bail jurisprudence
    (CrPC/BNSS s.482, liberty principles under Art.21, custodial interrogation)
  - No SC judgment on specific drone regulation → use administrative law principles
    (natural justice, proportionality, delegated legislation limits)
  - No SC judgment on specific employment contract clause → use Contract Act
    interpretation principles + restraint of trade jurisprudence

This module is purely logic/data — it adds NO LLM latency by default.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field


# ── Domain-specific governing principle catalogue ────────────────────────────
# Maps (domain keyword, sub-issue keyword) → list of governing SC principles
# with the key cases / constitutional provisions that embody them.

_PRINCIPLE_CATALOGUE: list[tuple[tuple[str, ...], list[str]]] = [
    # ── Criminal / Bail ──────────────────────────────────────────────────────
    (
        ("bail", "anticipatory bail", "custody", "arrest", "detention", "remand"),
        [
            "Liberty principles under Article 21 — no person shall be deprived of "
            "personal liberty except by procedure established by law (Maneka Gandhi v. "
            "Union of India, 1978).",
            "Bail is the rule, jail is the exception — established in Sanjay Chandra v. "
            "CBI (2012) 1 SCC 40 and reaffirmed across subsequent SC benches.",
            "Anticipatory bail jurisprudence under CrPC s.438 / BNSS s.482 — triple test: "
            "flight risk, tampering with evidence, repeat offence (Siddharam Satlingappa "
            "Mhetre v. State of Maharashtra, (2011) 1 SCC 694).",
            "Custodial interrogation necessity must be weighed against liberty rights — "
            "courts must record reasons for denying bail (Satender Kumar Antil v. CBI, 2022).",
            "Special statutes (PMLA, NDPS, UAPA) have reversed burden and twin conditions "
            "for bail — principle upheld in Vijay Madanlal Choudhary v. Union of India (2022).",
        ],
    ),
    # ── Criminal liability / offences ────────────────────────────────────────
    (
        ("cheating", "fraud", "dishonest", "misrepresentation", "deception",
         "inducement", "criminal breach of trust", "misappropriation"),
        [
            "Cheating requires both dishonest/fraudulent inducement AND delivery of property "
            "or damage — both elements essential (Dr. S. Dutt v. State of U.P., AIR 1966 SC 523).",
            "Mens rea — dishonest intention must exist AT THE TIME of inducement, not formed "
            "subsequently (Hira Lal Hari Lal Bhagwati v. CBI, 2003 SC).",
            "Civil remedy does not bar criminal prosecution for the same transaction "
            "(A.R. Antulay v. R.S. Nayak, 1984).",
            "Continuing offence doctrine — limitation runs from the last act of cheating, "
            "not the first (State of Rajasthan v. Ashok Kumar Kashyap, 2021).",
        ],
    ),
    # ── Money Laundering / PMLA ──────────────────────────────────────────────
    (
        ("money laundering", "pmla", "ed", "attachment", "proceeds of crime",
         "enforcement directorate", "provisional attachment"),
        [
            "PMLA attachment requires a predicate offence — attachment cannot survive "
            "if predicate case collapses (Radha Krishan Industries v. State of HP, 2021).",
            "180-day provisional attachment period is strict — Adjudicating Authority must "
            "confirm within 180 days or property is released (PMLA s.5(1)).",
            "Twin conditions for bail under PMLA s.45 — accused must show prima facie "
            "innocence AND no reasonable grounds to believe guilty "
            "(Vijay Madanlal Choudhary, 2022 SC).",
            "Right to due process in PMLA proceedings — natural justice applies even to "
            "provisional attachment (Nipriya Infra v. ED, 2020 Delhi HC).",
        ],
    ),
    # ── Constitution / Fundamental Rights ────────────────────────────────────
    (
        ("fundamental rights", "article 14", "article 19", "article 21", "article 32",
         "equality", "freedom of speech", "personal liberty", "writ",
         "constitutional validity", "arbitrary"),
        [
            "Article 14 — equality is substantive; any classification must have "
            "intelligible differentia with a rational nexus to the object "
            "(State of W.B. v. Anwar Ali Sarkar, 1952).",
            "Article 19(1)(g) — right to trade may be restricted only by 'reasonable "
            "restrictions' under Art.19(6); test is proportionality "
            "(Chintaman Rao v. State of M.P., 1950).",
            "Article 21 — due process must be fair, just and reasonable, not merely "
            "technically followed (Maneka Gandhi v. UoI, 1978).",
            "Doctrine of proportionality — state action must not be disproportionate to "
            "the legitimate aim (Om Kumar v. Union of India, 2001 SC).",
            "Doctrine of legitimate expectation — arises where there is a clear, "
            "unambiguous representation by the state (Union of India v. Hindustan "
            "Development Corporation, 1993 SC).",
        ],
    ),
    # ── Contracts ────────────────────────────────────────────────────────────
    (
        ("contract", "agreement", "specific performance", "breach", "damages",
         "consideration", "offer", "acceptance", "misrepresentation", "coercion",
         "undue influence", "frustration", "restraint of trade"),
        [
            "Specific performance is discretionary, not a matter of right — courts "
            "weigh hardship (Specific Relief Act s.20; Pramodkumar Ramanlal Mehta v. "
            "Ramanlal Mohanlal Mehta, 1995 SC).",
            "Liquidated damages clause in Indian contracts — if genuine pre-estimate of "
            "loss, courts enforce it; penalty clause is not enforceable beyond actual loss "
            "(ONGC v. Saw Pipes, (2003) 5 SCC 705).",
            "Restraint of trade post-termination is prima facie void under Contract Act "
            "s.27 unless the exception of sale of goodwill applies "
            "(Niranjan Shankar Golikari v. Century Spinning, 1967 SC).",
            "Force majeure / frustration — Indian courts apply s.56 narrowly; "
            "commercial hardship is insufficient (Energy Watchdog v. CERC, 2017 SC).",
        ],
    ),
    # ── Corporate / Company Law ──────────────────────────────────────────────
    (
        ("company", "director", "shareholder", "board", "oppression", "mismanagement",
         "minority shareholder", "corporate", "winding up", "nclt", "nclat"),
        [
            "Lifting of corporate veil — courts pierce only where there is fraud, "
            "improper conduct, or the company is an alter ego of the individual "
            "(Workmen of Associated Rubber Industries v. Assoc. Rubber, 1986 SC).",
            "Business judgment rule — courts defer to bona fide business decisions of "
            "directors absent fraud or mala fides (Tata Consultancy Services v. Cyrus "
            "Investments, 2021 SC).",
            "Oppression and mismanagement under Companies Act s.241-242 — requires "
            "conduct that is burdensome, harsh and wrongful to the minority "
            "(Scottish Co-operative Wholesale Society v. Meyer, 1959 HL; followed in India).",
            "IBC moratorium under s.14 is a complete stay on all proceedings against "
            "the corporate debtor — Essar Steel India v. Satish Kumar Gupta, 2020 SC.",
        ],
    ),
    # ── Employment / Labour ──────────────────────────────────────────────────
    (
        ("employment", "employee", "employer", "termination", "dismissal",
         "wrongful termination", "industrial dispute", "workman", "retrenchment",
         "labour", "service law", "reinstatement"),
        [
            "Termination of a 'workman' without following Industrial Disputes Act s.25F "
            "procedure is void — reinstatement with back wages is the default remedy "
            "(Bombay Union of Journalists v. The Hindu, 1961 SC).",
            "Principles of natural justice in domestic enquiry — opportunity of hearing "
            "is mandatory before dismissal on misconduct (Central Inland Water Transport "
            "Corporation v. Brojo Nath Ganguly, 1986 SC).",
            "Fixed-term contracts — termination at end of term is not retrenchment; "
            "no prior notice or compensation required (Uma Devi v. State of Karnataka, 2006 SC).",
            "Doctrine of precedent in service law — administrative authorities are bound "
            "by their own past consistent practice (State of Punjab v. Jagjit Singh, 2017 SC).",
        ],
    ),
    # ── Intellectual Property ────────────────────────────────────────────────
    (
        ("trademark", "copyright", "patent", "infringement", "passing off",
         "intellectual property", "ip", "trade secret"),
        [
            "Passing off — requires goodwill, misrepresentation, and damage; "
            "does not require registration (Reckitt & Colman Products v. Borden Inc., "
            "1990 HL; followed in Cadila Healthcare v. Cadila Pharmaceuticals, 2001 SC).",
            "Copyright — ideas are not protected; expression is; originality requires "
            "independent skill and effort (Eastern Book Company v. D.B. Modak, 2008 SC).",
            "Patent — lack of inventive step (obviousness) is the most common invalidation "
            "ground; prior art is construed from the date of priority (Novartis v. UoI, "
            "2013 SC).",
        ],
    ),
    # ── Regulatory / Administrative ──────────────────────────────────────────
    (
        ("regulatory", "regulator", "sebi", "rbi", "irdai", "administrative",
         "delegated legislation", "quasi-judicial", "notice", "show cause",
         "penalty", "investigation", "adjudication"),
        [
            "Natural justice — audi alteram partem (right to be heard) applies to any "
            "quasi-judicial or administrative action affecting rights "
            "(A.K. Kraipak v. UoI, 1970 SC).",
            "Proportionality in regulatory penalty — punishment must be proportionate to "
            "the gravity of the violation (Om Kumar v. UoI, 2001 SC).",
            "Delegated legislation — a regulation is ultra vires if it goes beyond the "
            "parent statute's scope (M/s Hukam Chand v. UoI, 1972 SC).",
            "Legitimate expectation — a regulator cannot change a settled practice "
            "without notice and opportunity (Navjyoti Coop. Group Housing Society v. UoI, "
            "1992 SC).",
        ],
    ),
    # ── Property / Real Estate ───────────────────────────────────────────────
    (
        ("property", "land", "title", "possession", "ownership", "acquisition",
         "transfer", "easement", "mortgage", "lease", "tenancy"),
        [
            "Title by adverse possession requires open, continuous, hostile possession "
            "for the statutory period — 12 years for private land, 30 years for government "
            "(Limitation Act 1963, Art.65; Karnataka Board of Wakf v. GOI, 2004 SC).",
            "Transfer of immovable property requires written instrument plus registration "
            "under Transfer of Property Act s.54 and Registration Act s.17 "
            "(Suraj Lamp & Industries v. State of Haryana, 2012 SC — GPA sales void).",
            "Landlord's right to evict — must follow state Rent Control Act procedure; "
            "eviction without court order is illegal (Sarup Singh v. Piara Singh, 1959 SC).",
        ],
    ),
]


# ── Gap detection ─────────────────────────────────────────────────────────────

_SC_AUTHORITY_SIGNALS = re.compile(
    r"(supreme court|INSC|SCC|AIR\s*\d{4}\s*SC|digiscr\.sci\.gov)",
    re.IGNORECASE,
)
_NOT_FOUND_SIGNALS = re.compile(
    r"(not found|no sc judgment|no supreme court|could not (find|locate|retrieve)|"
    r"NOT FOUND|no direct sc|no binding precedent)",
    re.IGNORECASE,
)


def has_sc_authority(notes: str) -> bool:
    """Return True if the research notes contain confirmed SC authority."""
    return bool(_SC_AUTHORITY_SIGNALS.search(notes))


def has_not_found_gap(notes: str) -> bool:
    """Return True if research notes explicitly log a NOT FOUND gap."""
    return bool(_NOT_FOUND_SIGNALS.search(notes))


def detect_principle_gap(
    notes: str,
    research_brief: str,
) -> bool:
    """Detect if the research has a gap where no direct SC authority was found.

    Returns True when:
    - Explicit NOT FOUND gap is logged, OR
    - No SC authority signals appear in notes
    """
    if not notes and not research_brief:
        return False
    combined = f"{notes} {research_brief}"
    return has_not_found_gap(combined) or not has_sc_authority(notes)


# ── Principle matching ────────────────────────────────────────────────────────

def _score_domain_match(brief_lower: str, keywords: tuple[str, ...]) -> int:
    """Count how many keywords from a domain appear in the brief."""
    return sum(1 for kw in keywords if re.search(r"\b" + re.escape(kw) + r"\b", brief_lower))


def get_governing_principles(
    research_brief: str,
    notes: str = "",
) -> list[str]:
    """Return governing SC principles relevant to the research brief.

    Searches the principle catalogue for domain keywords that appear
    in the brief and returns the associated principles (de-duplicated).
    """
    brief_lower = (research_brief + " " + notes).lower()
    scored: list[tuple[int, list[str]]] = []
    for keywords, principles in _PRINCIPLE_CATALOGUE:
        score = _score_domain_match(brief_lower, keywords)
        if score > 0:
            scored.append((score, principles))

    if not scored:
        return []

    # Sort by match score (highest first); take top-2 domains
    scored.sort(key=lambda x: x[0], reverse=True)
    seen: set[str] = set()
    result: list[str] = []
    for _, principles in scored[:2]:
        for p in principles:
            key = p[:60]
            if key not in seen:
                seen.add(key)
                result.append(p)

    return result


# ── Synthesis brief builder ───────────────────────────────────────────────────

@dataclass
class PrincipleSynthesisContext:
    """Enrichment context generated when direct SC authority is absent."""

    gap_detected: bool
    governing_principles: list[str] = field(default_factory=list)
    synthesis_instruction: str = ""


def build_principle_synthesis_context(
    research_brief: str,
    notes: str = "",
) -> PrincipleSynthesisContext:
    """Build a synthesis context for the writer when direct SC authority is missing.

    The context is injected into the writer prompt so the memo can:
    - Acknowledge the gap honestly
    - Apply governing principles to reach a reasoned conclusion
    - Avoid stopping or hallucinating
    """
    gap = detect_principle_gap(notes, research_brief)
    if not gap:
        return PrincipleSynthesisContext(gap_detected=False)

    principles = get_governing_principles(research_brief, notes)
    if not principles:
        instruction = (
            "No direct Supreme Court judgment was found on this specific issue. "
            "The memo should: (1) explicitly state that no binding SC precedent was "
            "retrieved on this exact question; (2) identify the closest relevant SC "
            "constitutional/statutory principles from the retrieved sources; "
            "(3) apply those principles by analogy to reach a reasoned conclusion; "
            "(4) mark the conclusion as [LIKELY] or [UNCERTAIN] accordingly."
        )
    else:
        principle_block = "\n".join(f"  - {p}" for p in principles)
        instruction = (
            "No direct Supreme Court judgment was found on this specific issue. "
            "Apply the following GOVERNING SC PRINCIPLES by analogy:\n"
            f"{principle_block}\n\n"
            "The memo should: (1) state that no binding SC precedent was retrieved "
            "on this exact question; (2) identify and apply the above governing "
            "principles to the specific facts; (3) mark the conclusion as [LIKELY] "
            "unless a VERIFIED High Court judgment directly answers the question."
        )

    return PrincipleSynthesisContext(
        gap_detected=True,
        governing_principles=principles,
        synthesis_instruction=instruction,
    )


def format_for_writer_prompt(ctx: PrincipleSynthesisContext) -> str:
    """Format the synthesis context as a block for injection into the writer prompt."""
    if not ctx.gap_detected:
        return ""
    lines = [
        "═══════════════════════════════════════════",
        "SC PRINCIPLE SYNTHESIS — No Direct Precedent Found",
        "═══════════════════════════════════════════",
        ctx.synthesis_instruction,
        "═══════════════════════════════════════════",
    ]
    return "\n".join(lines)
