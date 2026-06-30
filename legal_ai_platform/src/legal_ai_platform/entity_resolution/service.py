"""Platform-stage entity resolution (lightweight, pre-agent)."""

from __future__ import annotations

import logging
from typing import Any

from deep_research_from_scratch.config import config as app_config
from deep_research_from_scratch.entity_resolution.resolver import resolve_entity_sync
from deep_research_from_scratch.validation.models import ResolvedEntity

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
        try:
            return resolve_entity_sync(
                query,
                retrieval_client=retrieval_client,
                skip_verification=False,
            )
        except Exception as exc:
            logger.warning("Platform entity resolution failed: %s", exc)
            return None

    @staticmethod
    def to_context_dict(resolved: ResolvedEntity | None) -> dict | None:
        if resolved is None:
            return None
        return resolved.model_dump()
