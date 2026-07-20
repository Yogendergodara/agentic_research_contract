"""Tests for shared LLM API-key resolution.

Regression tests for the bug where HttpIntentLLM/HttpContractQaLLM/
HttpScopedLocateLLM/HttpScopedCompareLLM never checked GROQ_API_KEY, so the
review lane failed closed with "missing_api_key" under the standard
docker-compose config (LLM_API_KEY="", LLM_BASE_URL pointed at Groq).
"""

from __future__ import annotations

import pytest

from legal_ai_platform.llm_env import resolve_llm_api_key

_ALL_KEY_VARS = ("LLM_API_KEY", "GROQ_API_KEY", "OPENAI_API_KEY", "NVIDIA_API_KEY", "MISTRAL_API_KEY")


def _clear_all(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in _ALL_KEY_VARS:
        monkeypatch.delenv(var, raising=False)


def test_explicit_key_wins(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_all(monkeypatch)
    monkeypatch.setenv("GROQ_API_KEY", "groq-key")
    assert resolve_llm_api_key("explicit-key") == "explicit-key"


def test_explicit_empty_string_bypasses_env(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_all(monkeypatch)
    monkeypatch.setenv("GROQ_API_KEY", "groq-key")
    assert resolve_llm_api_key("") == ""


def test_falls_back_to_groq_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    """The exact bug: LLM_API_KEY="" (falsy) must fall through to GROQ_API_KEY."""
    _clear_all(monkeypatch)
    monkeypatch.setenv("LLM_API_KEY", "")
    monkeypatch.setenv("GROQ_API_KEY", "groq-key")
    assert resolve_llm_api_key(None) == "groq-key"


def test_llm_api_key_takes_priority(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_all(monkeypatch)
    monkeypatch.setenv("LLM_API_KEY", "llm-key")
    monkeypatch.setenv("GROQ_API_KEY", "groq-key")
    assert resolve_llm_api_key(None) == "llm-key"


@pytest.mark.parametrize(
    "var",
    ["OPENAI_API_KEY", "NVIDIA_API_KEY", "MISTRAL_API_KEY"],
)
def test_falls_back_to_other_providers(monkeypatch: pytest.MonkeyPatch, var: str) -> None:
    _clear_all(monkeypatch)
    monkeypatch.setenv(var, "provider-key")
    assert resolve_llm_api_key(None) == "provider-key"


def test_no_keys_set_returns_empty_string(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_all(monkeypatch)
    assert resolve_llm_api_key(None) == ""
