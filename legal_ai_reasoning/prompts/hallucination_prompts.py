"""Prompt templates for hallucination detection."""

DETECT_HALLUCINATION_PROMPT = """You are a legal hallucination detector.

Break GENERATED TEXT into discrete factual claims. For each claim, check whether SOURCE CONTEXT supports it.

Flag any claim that is:
- Not supported by SOURCE CONTEXT
- Partially fabricated (wrong dates, wrong section numbers, invented case names, etc.)
- Overstated beyond what SOURCE CONTEXT states

Return ONLY valid JSON matching this schema:
{json_schema}

GENERATED TEXT:
{generated_text}

SOURCE CONTEXT:
{source_context}
"""

DETECT_HALLUCINATION_SCHEMA = {
    "type": "object",
    "properties": {
        "has_hallucination": {"type": "boolean"},
        "flagged_claims": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "claim": {"type": "string"},
                    "reason": {"type": "string"},
                },
                "required": ["claim", "reason"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["has_hallucination", "flagged_claims"],
    "additionalProperties": False,
}
