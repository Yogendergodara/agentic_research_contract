from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass
class LLMResponse:
    text: str
    tokens_prompt: int
    tokens_completion: int
    latency_ms: int
    model_used: str
    finish_reason: str  # "stop", "length", "error"


class BaseLLMClient(ABC):
    """
    Every LLM provider (Mistral now, self-hosted vLLM later) implements this.
    No tool in this service should import a concrete client directly —
    always depend on this interface, injected via config.get_llm_client().
    """

    @abstractmethod
    async def complete(
        self,
        prompt: str,
        model_tier: str,  # "fast" | "medium" | "complex"
        max_tokens: int = 1000,
        temperature: float = 0.3,
        json_mode: bool = False,
        request_id: str | None = None,
    ) -> LLMResponse:
        """Single-turn completion. Must raise LLMProviderError on failure, never silently return empty."""
        ...

    @abstractmethod
    async def health_check(self) -> bool:
        """Return True if the provider is reachable."""
        ...


class LLMProviderError(Exception):
    def __init__(self, message: str, provider: str, status_code: int | None = None):
        self.provider = provider
        self.status_code = status_code
        super().__init__(message)
