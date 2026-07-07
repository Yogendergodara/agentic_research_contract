"""Proactive Mistral API rate limiter (1 req/s, 15 req/min).

Standalone package — enable via MISTRAL_RATE_LIMIT_ENABLED=true.
Remove by deleting this folder and the hook in review_agent llm_gateway.py.
"""

from mistral_rate_limit.limiter import acquire_slot, get_stats, reset

__all__ = ["acquire_slot", "get_stats", "reset"]
