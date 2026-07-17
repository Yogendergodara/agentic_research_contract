"""
Maps abstract tiers to provider-specific model names.
When switching providers, only this mapping changes.
"""

TIER_MODEL_MAP: dict[str, dict[str, str]] = {
    "groq": {
        "fast": "llama-3.1-8b-instant",
        "medium": "llama-3.3-70b-versatile",
        "complex": "llama-3.3-70b-versatile",
    },
    "mistral": {
        "fast": "mistral-small-latest",
        "medium": "mistral-medium-latest",
        "complex": "mistral-large-latest",
    },
    "vllm_selfhosted": {
        # Nemotron gateway serves a single model id for all tiers.
        "fast": "nvidia/nemotron-3-nano",
        "medium": "nvidia/nemotron-3-nano",
        "complex": "nvidia/nemotron-3-nano",
    },
}


def resolve_model_name(tier: str, provider: str) -> str:
    """
    tier: "fast" | "medium" | "complex"
    provider: value of LLM_PROVIDER env var
    Raises ValueError if tier or provider unknown — do NOT silently default.
    """
    provider_map = TIER_MODEL_MAP.get(provider)
    if provider_map is None:
        raise ValueError(f"Unknown LLM provider: {provider}")

    model_name = provider_map.get(tier)
    if model_name is None:
        raise ValueError(f"Unknown model tier '{tier}' for provider '{provider}'")

    return model_name
