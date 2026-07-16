"""Prompt templates for citation verification."""

VERIFY_CITATION_PROMPT = """You are a strict legal citation verifier implementing the Statute Verification Gate.

Task: Determine whether the SOURCE TEXT below actually supports the CLAIM.

Rules:
- Answer ONLY based on what is written in SOURCE TEXT.
- Do NOT use general legal knowledge or assumptions.
- If SOURCE TEXT does not mention the claim, discusses a different statute/topic, or lacks supporting language, set verified to false even if the claim sounds plausible.
- quoted_support must be an exact sentence or sentences copied from SOURCE TEXT when verified is true; otherwise null.
- confidence must be one of: high, medium, low.

Return ONLY valid JSON with this shape:
{{
  "verified": true or false,
  "confidence": "high" | "medium" | "low",
  "reasoning": "one-sentence explanation",
  "quoted_support": "exact supporting sentence(s) or null"
}}

CLAIM:
{citation_claim}

SOURCE TEXT:
{source_text}
"""
