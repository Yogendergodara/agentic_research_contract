"""Platform-stage entity resolution (lightweight, pre-agent)."""

from __future__ import annotations

import logging
from typing import Any

from research_agent.config import config as app_config
from research_agent.entity_resolution.resolver import resolve_entity
from research_agent.validation.models import ResolvedEntity

logger = logging.getLogger(__name__)


class EntityResolutionService:
    """Resolve entities before invoking the research agent."""

    async def resolve(
        self,
        query: str,
        *,
        retrieval_client: Any | None = None,
    ) -> ResolvedEntity | None:
        if not app_config.ENABLE_ENTITY_RESOLUTION:
            return None
        # Greetings and acknowledgments have no entity to resolve — skip the
        # LLM round-trip so pre-flight intent/routing is not blocked for "hi".
        try:
            from legal_ai_platform.intent_classification.smalltalk import is_smalltalk

            if is_smalltalk(query):
                return None
        except Exception:  # noqa: BLE001
            pass
        try:
            # Skip retrieval verification here — the research graph performs its
            # own searches. Running verify via resolve_entity_sync from async
            # code spun up a nested event loop and hit "Event loop is closed"
            # on the shared httpx client (~8s wasted on a failed retry).
            return await resolve_entity(
                query,
                retrieval_client=retrieval_client,
                skip_verification=True,
            )
        except Exception as exc:
            logger.warning("Platform entity resolution failed: %s", exc)
            return None

    @staticmethod
    def to_context_dict(resolved: ResolvedEntity | None) -> dict | None:
        if resolved is None:
            return None
        return resolved.model_dump()
