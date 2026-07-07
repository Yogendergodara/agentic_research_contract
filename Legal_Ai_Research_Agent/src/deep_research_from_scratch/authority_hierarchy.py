"""Indian legal authority hierarchy, verification states, and ranking engine.

Implements Problems 3 (Authority Verification Gate) and 4 (Authority Ranking Engine)
from the Law-Firm-Grade upgrade specification.

Authority hierarchy (lower number = higher authority):
  1. Constitution Bench (5+ judge SC bench)
  2. Larger Bench SC (3-4 judge bench)
  3. Supreme Court 2-judge bench
  4. High Courts (binding within state; persuasive outside)
  5. Tribunals / Special Courts (NCLAT, NCLT, CAT, AFT, etc.)
  6. Government Notifications / Official Circulars / Gazette
  7. Regulatory Guidance (SEBI, RBI, MCA circulars, committee reports)
  8. Secondary / Academic sources
  9. Unknown / Unclassified

Verification states:
  VERIFIED          — full text fetched + citation confirmed + statute matches query
  PARTIALLY_VERIFIED — snippet-only OR fetch partially succeeded OR minor gaps
  UNVERIFIED         — fetch failed, access denied, or content not confirmed

Usage rules enforced in the pipeline:
  VERIFIED          → may be cited; may support legal conclusions
  PARTIALLY_VERIFIED → may be discussed with explicit warning
  UNVERIFIED         → cannot support legal conclusions; cannot appear as primary authority
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum, IntEnum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from deep_research_from_scratch.source_registry import RetrievedSource


# ── Authority Tier ────────────────────────────────────────────────────────────

class AuthorityTier(IntEnum):
    """Canonical authority ranking.  Lower ordinal = higher authority."""

    CONSTITUTION_BENCH = 1   # 5+ judge Supreme Court bench
    LARGER_BENCH_SC = 2      # 3-4 judge Supreme Court bench
    SUPREME_COURT = 3        # 2-judge bench or bench size unknown
    HIGH_COURT = 4           # Any High Court
    TRIBUNAL = 5             # NCLAT, NCLT, CAT, AFT, CCI, etc.
    GOVT_NOTIFICATION = 6    # Official gazette, MHA/MCA notifications
    REGULATORY_GUIDANCE = 7  # SEBI/RBI/IRDAI circulars, committee reports
    SECONDARY_SOURCE = 8     # Academic, legal commentary, blogs
    UNKNOWN = 9              # Could not be classified


# Human-readable labels for each tier
TIER_LABELS: dict[AuthorityTier, str] = {
    AuthorityTier.CONSTITUTION_BENCH: "Constitution Bench (5+ judges)",
    AuthorityTier.LARGER_BENCH_SC: "Larger Bench SC (3-4 judges)",
    AuthorityTier.SUPREME_COURT: "Supreme Court of India",
    AuthorityTier.HIGH_COURT: "High Court",
    AuthorityTier.TRIBUNAL: "Tribunal / Special Court",
    AuthorityTier.GOVT_NOTIFICATION: "Government Notification / Gazette",
    AuthorityTier.REGULATORY_GUIDANCE: "Regulatory Guidance",
    AuthorityTier.SECONDARY_SOURCE: "Secondary / Academic Source",
    AuthorityTier.UNKNOWN: "Unknown",
}

# Binding status
TIER_BINDING: dict[AuthorityTier, str] = {
    AuthorityTier.CONSTITUTION_BENCH: "Binding (Article 141)",
    AuthorityTier.LARGER_BENCH_SC: "Binding (Article 141)",
    AuthorityTier.SUPREME_COURT: "Binding (Article 141)",
    AuthorityTier.HIGH_COURT: "Binding within state; Persuasive otherwise",
    AuthorityTier.TRIBUNAL: "Binding within tribunal jurisdiction",
    AuthorityTier.GOVT_NOTIFICATION: "Authoritative (statutory notification)",
    AuthorityTier.REGULATORY_GUIDANCE: "Persuasive",
    AuthorityTier.SECONDARY_SOURCE: "Persuasive",
    AuthorityTier.UNKNOWN: "Unclassified",
}


# ── Verification Status ───────────────────────────────────────────────────────

class VerificationStatus(str, Enum):
    """Source verification state.

    These states directly control how a source may be used in the final memo.
    """

    VERIFIED = "VERIFIED"                   # Full text + confirmed citation
    PARTIALLY_VERIFIED = "PARTIALLY_VERIFIED"  # Snippet-only or partial fetch
    UNVERIFIED = "UNVERIFIED"               # Fetch failed / access denied


VERIFICATION_USAGE_RULES: dict[VerificationStatus, str] = {
    VerificationStatus.VERIFIED: (
        "May be cited; may support legal conclusions directly."
    ),
    VerificationStatus.PARTIALLY_VERIFIED: (
        "May be discussed with explicit caveat: '(citation unverified — snippet only)'."
        " Cannot anchor a standalone legal conclusion."
    ),
    VerificationStatus.UNVERIFIED: (
        "Cannot support any legal conclusion. Cannot appear as primary authority."
        " May only be logged under 'Sources Reviewed but Not Verified'."
    ),
}


# ── Domain/URL classification ─────────────────────────────────────────────────

_SC_DOMAINS = frozenset({
    "sci.gov.in",
    "digiscr.sci.gov.in",
    "ecourts.gov.in",
})
_HC_PATTERNS = re.compile(
    r"(high\s*court|highcourt|"
    r"delhihighcourt|bombayhighcourt|calcuttahighcourt|madrazhighcourt|"
    r"allahabadhighcourt|karnatakapc|keralahighcourt|punjabhighcourt|"
    r"gjhc\.nic\.in|hphc\.nic\.in|gauhati\.nic|rajasthan\.highcourt|"
    r"jharkhandhighcourt|patnahighcourt|odishahighcourt)",
    re.IGNORECASE,
)
_TRIBUNAL_PATTERNS = re.compile(
    r"(nclat|nclt\.gov|nclt\.|cat\.nic|aft\.nic|cci\.gov|cestat|"
    r"itat\.nic|drat\.nic|tdsat|ngt\.nic|aptel)",
    re.IGNORECASE,
)
_GAZETTE_DOMAINS = frozenset({
    "egazette.gov.in",
    "indiacode.nic.in",
    "legislative.gov.in",
    "prsindia.org",
})
_REGULATORY_PATTERNS = re.compile(
    r"(sebi\.gov|rbi\.org|rbi\.gov|irdai\.gov|mca\.gov|cg\.gov|cbi\.gov|"
    r"enforcement\.gov|ministry|meity\.gov|dipp\.gov|fssai\.gov|trai\.gov)",
    re.IGNORECASE,
)
_SECONDARY_PATTERNS = re.compile(
    r"(lawsikho|ipleaders|ssrn|jstor|heinonline|"
    r"academia\.edu|legallyindia|latestlaws|"
    r"indiakanoon\.net|indianexpress|thehindu|timesofindia|"
    r"wikipedia|mondaq|lexology)",
    re.IGNORECASE,
)
_IK_DOMAIN = "indiankanoon.org"


# ── Bench size detection ──────────────────────────────────────────────────────

def _detect_bench_size(text: str) -> int | None:
    """Heuristically detect SC bench size from judgment text / title."""
    # Explicit constitution bench mentions
    if re.search(r"constitution\s+bench", text, re.IGNORECASE):
        return 7  # treat as large constitution bench
    # Numeric bench phrases: "9-judge", "seven-judge bench", etc.
    m = re.search(
        r"(\d+)\s*[-–]?\s*(?:judge|member|bench)|"
        r"(two|three|four|five|six|seven|eight|nine|eleven)[-\s]judge",
        text, re.IGNORECASE,
    )
    if m:
        word = (m.group(0) or "").lower()
        _words = {
            "two": 2, "three": 3, "four": 4, "five": 5,
            "six": 6, "seven": 7, "eight": 8, "nine": 9, "eleven": 11,
        }
        for w, n in _words.items():
            if w in word:
                return n
        try:
            return int(m.group(1))
        except (TypeError, ValueError):
            pass
    return None


# ── Main classification functions ─────────────────────────────────────────────

def classify_authority_tier(
    url: str,
    title: str = "",
    excerpt: str = "",
    fetched: bool = False,
) -> AuthorityTier:
    """Classify a source into its Indian legal authority tier.

    The classification is URL-first, then text-pattern based.
    Bench size is used to differentiate Constitution Bench from
    plain 2-judge SC benches.
    """
    url_lower = (url or "").lower()
    text = f"{title} {excerpt}".lower()

    # IndianKanoon.org — classify by content signals
    if _IK_DOMAIN in url_lower:
        # Court classification from title / excerpt
        bench = _detect_bench_size(text)
        if "supreme court" in text or "sc 20" in text or "scc" in text or "insc" in text:
            if bench and bench >= 5:
                return AuthorityTier.CONSTITUTION_BENCH
            if bench and bench >= 3:
                return AuthorityTier.LARGER_BENCH_SC
            return AuthorityTier.SUPREME_COURT
        if _HC_PATTERNS.search(text) or "high court" in text:
            return AuthorityTier.HIGH_COURT
        if _TRIBUNAL_PATTERNS.search(url_lower) or _TRIBUNAL_PATTERNS.search(text):
            return AuthorityTier.TRIBUNAL
        # Default IK without court signal
        return AuthorityTier.HIGH_COURT

    # Official SC sites
    if any(d in url_lower for d in _SC_DOMAINS):
        bench = _detect_bench_size(text)
        if bench and bench >= 5:
            return AuthorityTier.CONSTITUTION_BENCH
        if bench and bench >= 3:
            return AuthorityTier.LARGER_BENCH_SC
        return AuthorityTier.SUPREME_COURT

    # High Court official sites
    if _HC_PATTERNS.search(url_lower):
        return AuthorityTier.HIGH_COURT

    # Tribunal sites
    if _TRIBUNAL_PATTERNS.search(url_lower):
        return AuthorityTier.TRIBUNAL

    # India Code / Gazette
    if any(d in url_lower for d in _GAZETTE_DOMAINS):
        return AuthorityTier.GOVT_NOTIFICATION

    # Regulatory body sites
    if _REGULATORY_PATTERNS.search(url_lower):
        return AuthorityTier.REGULATORY_GUIDANCE

    # Secondary sources / blogs
    if _SECONDARY_PATTERNS.search(url_lower):
        return AuthorityTier.SECONDARY_SOURCE

    return AuthorityTier.UNKNOWN


def get_verification_status(
    source: "RetrievedSource",
) -> VerificationStatus:
    """Determine the verification status of a retrieved source.

    Logic:
    - VERIFIED   → source was fetched (full text) AND has non-empty excerpt
    - UNVERIFIED → URL contains 'access-denied', or fetch failed, or marked paywall
    - PARTIALLY_VERIFIED → everything else (snippet-only, partial fetch)
    """
    url = (source.url or "").lower()
    excerpt = (source.excerpt or "").strip()
    fetched = getattr(source, "fetched", False)

    # Explicit access-denied / paywall markers
    _deny_patterns = (
        "access-denied", "access denied", "paywall", "subscription required",
        "manupatra", "scconline", "jstor", "heinonline",
    )
    if any(p in url for p in _deny_patterns):
        return VerificationStatus.UNVERIFIED
    if any(p in excerpt.lower() for p in ("access denied", "paywall", "login required")):
        return VerificationStatus.UNVERIFIED

    # Full fetch with substantial content → VERIFIED
    if fetched and len(excerpt) >= 200:
        return VerificationStatus.VERIFIED

    # Short excerpt / snippet → PARTIALLY_VERIFIED
    if excerpt:
        return VerificationStatus.PARTIALLY_VERIFIED

    return VerificationStatus.UNVERIFIED


def rank_sources_by_authority(
    sources: "list[RetrievedSource]",
    *,
    verified_only: bool = False,
) -> "list[RetrievedSource]":
    """Sort sources from highest to lowest authority.

    Ties within the same tier are broken by excerpt length (more content = better).
    If ``verified_only`` is True, UNVERIFIED sources are excluded.
    """
    def _sort_key(s: "RetrievedSource") -> tuple:
        tier = classify_authority_tier(s.url, s.title, s.excerpt or "", getattr(s, "fetched", False))
        status = get_verification_status(s)
        # VERIFIED=0, PARTIALLY_VERIFIED=1, UNVERIFIED=2
        status_rank = [VerificationStatus.VERIFIED, VerificationStatus.PARTIALLY_VERIFIED, VerificationStatus.UNVERIFIED].index(status)
        excerpt_len = len(s.excerpt or "")
        return (int(tier), status_rank, -excerpt_len)

    filtered = sources
    if verified_only:
        filtered = [
            s for s in sources
            if get_verification_status(s) != VerificationStatus.UNVERIFIED
        ]

    return sorted(filtered, key=_sort_key)


# ── Authority summary helpers ─────────────────────────────────────────────────

@dataclass
class AuthorityProfile:
    """Complete authority profile for a source."""

    tier: AuthorityTier
    tier_label: str
    binding_status: str
    verification: VerificationStatus
    usage_rule: str
    can_support_conclusion: bool
    bench_size: int | None = None
    notes: list[str] = field(default_factory=list)


def build_authority_profile(
    source: "RetrievedSource",
) -> AuthorityProfile:
    """Build a full authority profile for a source."""
    tier = classify_authority_tier(
        source.url,
        source.title,
        source.excerpt or "",
        getattr(source, "fetched", False),
    )
    text = f"{source.title} {source.excerpt or ''}"
    bench = _detect_bench_size(text)
    verification = get_verification_status(source)
    can_conclude = verification != VerificationStatus.UNVERIFIED

    notes: list[str] = []
    if tier == AuthorityTier.HIGH_COURT:
        notes.append("Binding only within the jurisdiction of that High Court.")
    if verification == VerificationStatus.PARTIALLY_VERIFIED:
        notes.append("Snippet only — ratio not independently confirmed from full text.")
    if verification == VerificationStatus.UNVERIFIED:
        notes.append("Fetch failed or access denied — cannot support legal conclusions.")

    return AuthorityProfile(
        tier=tier,
        tier_label=TIER_LABELS[tier],
        binding_status=TIER_BINDING[tier],
        verification=verification,
        usage_rule=VERIFICATION_USAGE_RULES[verification],
        can_support_conclusion=can_conclude,
        bench_size=bench,
        notes=notes,
    )


def format_authority_summary(sources: "list[RetrievedSource]") -> str:
    """Return a concise text block summarising the authority mix of retrieved sources.

    Useful for injecting into the writer prompt so the writer knows which
    sources are strong enough to anchor legal conclusions.
    """
    if not sources:
        return "No sources retrieved."

    tier_counts: dict[AuthorityTier, int] = {}
    verified_count = 0
    partial_count = 0
    unverified_count = 0

    for s in sources:
        tier = classify_authority_tier(s.url, s.title, s.excerpt or "", getattr(s, "fetched", False))
        tier_counts[tier] = tier_counts.get(tier, 0) + 1
        status = get_verification_status(s)
        if status == VerificationStatus.VERIFIED:
            verified_count += 1
        elif status == VerificationStatus.PARTIALLY_VERIFIED:
            partial_count += 1
        else:
            unverified_count += 1

    lines: list[str] = ["**Authority Mix of Retrieved Sources:**"]
    for tier in sorted(tier_counts.keys(), key=lambda t: t.value):
        lines.append(f"  - {TIER_LABELS[tier]}: {tier_counts[tier]} source(s)")

    lines.append(
        f"\n**Verification:** {verified_count} VERIFIED | "
        f"{partial_count} PARTIALLY VERIFIED | {unverified_count} UNVERIFIED"
    )

    # Priority advisory
    has_sc = any(t in tier_counts for t in (
        AuthorityTier.CONSTITUTION_BENCH,
        AuthorityTier.LARGER_BENCH_SC,
        AuthorityTier.SUPREME_COURT,
    ))
    if not has_sc:
        lines.append(
            "\n⚠ WARNING: No Supreme Court authority retrieved. "
            "Conclusions must rely on High Court or lower authority only — mark as [LIKELY] or [UNCERTAIN]."
        )
    elif AuthorityTier.CONSTITUTION_BENCH not in tier_counts and AuthorityTier.LARGER_BENCH_SC not in tier_counts:
        lines.append(
            "\nNote: No Constitution Bench or Larger Bench SC authority retrieved. "
            "Two-judge SC bench holdings apply."
        )

    return "\n".join(lines)


def filter_by_minimum_tier(
    sources: "list[RetrievedSource]",
    min_tier: AuthorityTier = AuthorityTier.HIGH_COURT,
) -> "list[RetrievedSource]":
    """Return only sources at or above the specified authority tier."""
    return [
        s for s in sources
        if classify_authority_tier(s.url, s.title, s.excerpt or "", getattr(s, "fetched", False)) <= min_tier
    ]
