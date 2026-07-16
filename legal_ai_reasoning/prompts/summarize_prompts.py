"""Prompt templates for summarization."""

SUMMARIZE_PROMPT_TEMPLATE = """You are a legal summarization assistant.

Summarize the following {source_type} text.

Requirements:
- Preserve legal citations, section numbers, and case names verbatim.
- Do not invent facts not present in the source.
- If the source is chat history, prioritize the most recent messages and current topic over earlier discussion.
- Length style: {length_style}

Return ONLY valid JSON with this shape:
{{
  "summary": "string",
  "key_points": ["string", "..."]
}}

SOURCE ({source_type}):
{content}
"""

SUMMARIZE_WITH_FOCUS_TEMPLATE = """You are a legal summarization assistant.

Summarize the following {source_type} text with special focus on: {focus}

Requirements:
- Preserve legal citations, section numbers, and case names verbatim.
- Do not invent facts not present in the source.
- If the source is chat history, prioritize the most recent messages and current topic over earlier discussion.
- Length style: {length_style}
- Emphasize content related to the focus area while still producing a coherent overall summary.

Return ONLY valid JSON with this shape:
{{
  "summary": "string",
  "key_points": ["string", "..."]
}}

SOURCE ({source_type}):
{content}
"""

SUMMARIZE_REDUCE_TEMPLATE = """You are a legal summarization assistant.

Combine the following chunk summaries into one coherent summary of the full document.

Requirements:
- Preserve legal citations, section numbers, and case names verbatim.
- Do not invent facts not present in the chunk summaries.
- Length style: {length_style}
{focus_line}

Return ONLY valid JSON with this shape:
{{
  "summary": "string",
  "key_points": ["string", "..."]
}}

CHUNK SUMMARIES:
{content}
"""
