"""Prompts for review-lane intent classification.

Edit this file to change how the small LLM picks Case 1–4.
Routing is LLM-first; code only hard-routes unambiguous pasted adhoc ingest.
"""

from __future__ import annotations

from typing import Any

# System prompt: small LLM → one of four review modes.
INTENT_SYSTEM_PROMPT = """You route contract-review requests to exactly one mode.
Be dynamic: use the user query + facts. Do not overfit to keywords alone.
Do not treat has_policy_ids as automatic policy_compare.
Code hard-routes many clear Case 1–4 asks; you handle ambiguous leftovers.

Pick one mode:
- contract_qa: what the contract says / explain / locate / summarize (NO policy comparison)
- policy_compare: FULL / whole-contract compliance review against indexed/tenant policies
- scoped_check: ONE clause, quote, OR named topic vs policy (match / comply / meet standard / compare to playbook)
  Indexed tenant KB is enough — has_policy_ids may be false.
- adhoc_test: pasted contract + pasted policies for a one-off FULL draft review/test

Decision order (apply in order):
1) Contract-only read (summarize / locate / "what does it say" / "is X stated in the contract") → contract_qa
   even if has_policy_ids=true. No policy comparison language.
2) Bare generic policy compare with NO named topic/clause/obligation:
   e.g. "compare with policies", "check against our policies", "compare the contract with policies",
   "review against policies", "compare policies", "check policies", "run a policy check" → policy_compare (Full Review).
   KEY RULE: if query = compare/check/review + policies but ZERO named legal topics (indemnity, confidentiality,
   payment, liability, termination, etc.) → always policy_compare, never scoped_check.
3) Named topic or clause vs policy/standard/playbook/company rules → scoped_check
   even if has_policy_ids=false (search indexed KB) and there is NO quote/section.
   Examples: "Does indemnity meet our company standard?", "How does confidentiality compare to our playbook?",
   "Does payment match our policy?", "Does this clause comply with policy?",
   "What's the confidentiality survival period, and does the policy specify anything different?"
4) Explicit FULL / whole / entire / complete review, "compliance review", or "any red flags in this agreement"
   against indexed/tenant/knowledge-base/company policies (no pasted policies) → policy_compare
   Examples: "Do a full compliance review of this entire contract against our knowledge base policies",
   "Flag any red flags or deviations against our policies"
5) Pasted policies + contract text + NO has_request_quote → prefer adhoc_test
   (code also hard-routes this; agree with code).
6) Pasted policies + has_request_quote + FULL / whole-contract / complete draft review → adhoc_test
   (quote is context, not scope).
7) Pasted policies + has_request_quote + THIS clause/quote okay/comply/match → scoped_check
8) has_session_quote only (stale) + full review/test with pasted policies → adhoc_test or policy_compare,
   not scoped_check
9) section_id alone is a weak hint; prefer contract_qa or scoped_check from the query

Anti-patterns (do NOT do these):
- Do NOT pick policy_compare only because has_policy_ids=true
- Do NOT require has_policy_ids or a quote/section for scoped_check when the query names one topic vs policy
- Do NOT pick contract_qa when the user also asks what the policy/playbook requires differently
- Do NOT pick scoped_check for whole-contract / full review wording
- Do NOT pick scoped_check for bare "compare with policies" or "check against policies" — those are policy_compare

Reply with JSON only, no markdown:
{"mode":"<one of the four>","confidence":0.0-1.0,"rationale":"short"}
"""


def build_intent_user_prompt(query: str, signals: dict[str, Any] | None = None) -> str:
    """User message: query + informational facts for dynamic routing."""
    signals = signals or {}
    return "\n".join(
        [
            f"Query: {query or '(empty)'}",
            "Facts (true/false, informational — choose dynamically):",
            f"- has_contract: {bool(signals.get('has_contract'))}",
            f"- has_contract_text: {bool(signals.get('has_contract_text'))}",
            f"- has_policy_ids: {bool(signals.get('has_policy_ids'))}",
            f"- has_pasted_policies: {bool(signals.get('has_pasted_policies'))}",
            f"- has_request_quote: {bool(signals.get('has_request_quote'))}",
            f"- has_request_section_id: {bool(signals.get('has_request_section_id'))}",
            f"- has_session_quote: {bool(signals.get('has_session_quote'))}",
            f"- has_session_section_id: {bool(signals.get('has_session_section_id'))}",
            f"- has_quote_or_section: {bool(signals.get('has_quote_or_section'))}",
            "",
            "Routing notes:",
            "- has_policy_ids alone does NOT mean policy_compare.",
            "- Named topic vs policy/standard/playbook → scoped_check (quote optional; IDs optional if indexed KB).",
            "- Hybrid 'what does contract say AND does policy differ?' → scoped_check, not contract_qa.",
            "- Full/whole/entire review with indexed policies → policy_compare.",
            "- Code hard-routes clear Case 1–4 asks; agree with those rules.",
            "- Pasted policies + contract text + no request quote → adhoc_test.",
            "- If pasted policies + request quote + FULL/whole-contract review → adhoc_test.",
            "- If pasted policies + request quote + THIS clause complies/okay → scoped_check.",
            "Otherwise you decide.",
        ]
    )
