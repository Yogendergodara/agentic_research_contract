from model_router import resolve_model_name


def test_resolve_model_name_groq_fast():
    assert resolve_model_name("fast", "groq") == "llama-3.1-8b-instant"


def test_resolve_model_name_groq_complex():
    assert resolve_model_name("complex", "groq") == "llama-3.3-70b-versatile"


def test_resolve_model_name_mistral_medium():
    assert resolve_model_name("medium", "mistral") == "mistral-medium-latest"


def test_resolve_model_name_vllm_fast():
    assert resolve_model_name("fast", "vllm_selfhosted") == "mistral-7b-instruct-q4"


def test_unknown_tier_raises():
    import pytest

    with pytest.raises(ValueError, match="Unknown model tier"):
        resolve_model_name("invalid", "mistral")


def test_unknown_provider_raises():
    import pytest

    with pytest.raises(ValueError, match="Unknown LLM provider"):
        resolve_model_name("fast", "openai")
