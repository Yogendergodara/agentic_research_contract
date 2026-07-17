import os

from dotenv import load_dotenv

from legal_ai_reasoning.clients.base_llm_client import BaseLLMClient

load_dotenv()

LLM_PROVIDER = os.getenv("LLM_PROVIDER", "groq")
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")
PORT = int(os.getenv("PORT", "8003"))
DEFAULT_TIMEOUT_SECONDS = int(os.getenv("EXTERNAL_TIMEOUT_SECONDS", "30"))

_client_instance: BaseLLMClient | None = None


def get_llm_client() -> BaseLLMClient:
    """Singleton factory — instantiate once, reuse across requests."""
    global _client_instance
    if _client_instance is None:
        if LLM_PROVIDER == "groq":
            from legal_ai_reasoning.clients.groq_client import GroqClient

            _client_instance = GroqClient()
        elif LLM_PROVIDER == "mistral":
            from legal_ai_reasoning.clients.mistral_client import MistralClient

            _client_instance = MistralClient()
        elif LLM_PROVIDER == "vllm_selfhosted":
            from legal_ai_reasoning.clients.vllm_client import VLLMClient

            _client_instance = VLLMClient()
        else:
            raise ValueError(f"Unknown LLM_PROVIDER: {LLM_PROVIDER}")
    return _client_instance


def reset_llm_client() -> None:
    """Reset singleton — used in tests."""
    global _client_instance
    _client_instance = None


def set_llm_client(client: BaseLLMClient) -> None:
    """Inject a client instance — used in tests."""
    global _client_instance
    _client_instance = client
