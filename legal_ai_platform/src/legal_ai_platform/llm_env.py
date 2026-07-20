"""Shared LLM API-key resolution, matching the platform's provider convention
(research_agent/model_config.py) — used wherever an HTTP LLM client resolves
its own key when one isn't passed in explicitly.
"""

from __future__ import annotations

import os


def resolve_llm_api_key(explicit: str | None = None) -> str:
    """Resolve an LLM API key from env vars in provider-priority order."""
    if explicit is not None:
        return explicit
    return (
        os.getenv("REVIEW_LLM_API_KEY")
        or os.getenv("LLM_API_KEY")
        or os.getenv("GROQ_API_KEY")
        or os.getenv("OPENAI_API_KEY")
        or os.getenv("NVIDIA_API_KEY")
        or os.getenv("MISTRAL_API_KEY")
        or ""
    )
