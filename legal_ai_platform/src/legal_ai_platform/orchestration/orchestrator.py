"""Query orchestrator — classifies, routes, and invokes agents."""

from __future__ import annotations

import asyncio
import logging
import time
from collections import OrderedDict
from typing import NoReturn

from legal_ai_platform.agents.base.base_agent import BaseAgent
from legal_ai_platform.models.agent import AgentRequest, AgentResponse
from legal_ai_platform.observability.events import AgentSelected, Failure, Latency, QueryReceived
from legal_ai_platform.observability.hooks import HookRegistry
from legal_ai_platform.orchestration.classifier import TaskClassifier
from legal_ai_platform.orchestration.registry import AgentRegistry
from legal_ai_platform.session.service import SessionService

logger = logging.getLogger(__name__)


class AgentNotFoundError(Exception):
    """Raised when no agent is registered for the classified task type."""


class ReviewPayloadError(ValueError):
    """Raised when a review request is missing required fields."""


class _NullAsyncLock:
    """No-op async context manager used when there is nothing to serialize."""

    async def __aenter__(self) -> None:
        return None

    async def __aexit__(self, *exc_info: object) -> bool:
        return False


_NULL_LOCK = _NullAsyncLock()


class _SessionLockRegistry:
    """Bounded pool of per-session asyncio locks.

    Two concurrent requests for the *same* thread_id would otherwise race on
    load -> mutate -> persist (lost updates / duplicated turns). Locks are
    keyed by tenant+thread so unrelated sessions stay fully concurrent.
    Bounded + LRU-evicted (unlocked entries only) so long-running processes
    don't accumulate one Lock per session forever.
    """

    def __init__(self, max_size: int = 10_000) -> None:
        self._locks: OrderedDict[str, asyncio.Lock] = OrderedDict()
        self._max_size = max_size

    def get(self, key: str) -> asyncio.Lock:
        lock = self._locks.get(key)
        if lock is not None:
            self._locks.move_to_end(key)
            return lock
        if len(self._locks) >= self._max_size:
            for existing_key, existing_lock in list(self._locks.items()):
                if not existing_lock.locked():
                    del self._locks[existing_key]
                if len(self._locks) < self._max_size:
                    break
        lock = asyncio.Lock()
        self._locks[key] = lock
        return lock


class QueryOrchestrator:
    """Receive user queries, classify, select agent, invoke, and return response."""

    def __init__(
        self,
        registry: AgentRegistry,
        classifier: TaskClassifier | None = None,
        hooks: HookRegistry | None = None,
        session_service: SessionService | None = None,
    ) -> None:
        self.registry = registry
        self.classifier = classifier or TaskClassifier()
        self.hooks = hooks or HookRegistry()
        self.session_service = session_service
        self._session_locks = _SessionLockRegistry()

    def resolve(self, request: AgentRequest) -> tuple[str, BaseAgent]:
        """Classify and select the agent for a request (no session/memory handling — see ``handle``)."""
        context = request.effective_context()
        task_type = self.classifier.classify(request.query, request.task_type, context)

        self.hooks.emit(QueryReceived(query=request.query, task_type=task_type))

        agent = self.registry.get(task_type)
        if agent is None:
            fallback_type = self.classifier.DEFAULT_TASK_TYPE
            agent = self.registry.get(fallback_type)
            if agent is None or task_type == fallback_type:
                self._raise_agent_not_found(task_type)
            logger.info(
                "No agent for classified task_type=%s; falling back to %s",
                task_type,
                fallback_type,
            )
            task_type = fallback_type

        self.hooks.emit(AgentSelected(task_type=task_type, agent_type=agent.agent_type))
        return task_type, agent

    async def handle(self, request: AgentRequest) -> AgentResponse:
        """Process a user query end-to-end with unified session memory."""
        started = time.perf_counter()
        session_svc = self.session_service

        session_id = (
            session_svc.resolve_thread_id(request.session_id)
            if session_svc
            else (request.session_id or "")
        )
        tenant_id = request.tenant_id or "default"

        # Serialize concurrent requests for the *same* session (load -> mutate
        # -> persist would otherwise race and lose/duplicate turns); unrelated
        # sessions are unaffected and remain fully concurrent.
        lock = (
            self._session_locks.get(f"{tenant_id}:{session_id}")
            if session_svc is not None
            else None
        )
        async with (lock or _NULL_LOCK):
            session = None
            if session_svc is not None:
                # Blocking DB/file I/O — offload so it doesn't stall the event
                # loop for other in-flight requests.
                session = await asyncio.to_thread(
                    session_svc.load_or_create, session_id, tenant_id
                )
                session_svc.stamp_matter_id(session, request.matter_id)
                session_svc.append_user_turn(
                    session, request.query, matter_id=request.matter_id
                )
                session_svc.capture_matter_from_request(session, request)

                effective_context = request.effective_context()
                task_type_preview = self.classifier.classify(
                    request.query,
                    request.task_type,
                    effective_context,
                )
                memory_snippets, memory_hits = await session_svc.prefetch_long_term_memory(
                    session, request.query, task_type_preview
                )
                agent_request = session_svc.enrich_request(
                    request,
                    session,
                    memory_snippets=memory_snippets,
                    memory_hits=memory_hits,
                )
            else:
                agent_request = request.model_copy(update={"session_id": session_id or request.session_id})

            effective_context = agent_request.effective_context()
            task_type = self.classifier.classify(
                agent_request.query,
                agent_request.task_type,
                effective_context,
            )

            self.hooks.emit(
                QueryReceived(query=agent_request.query, task_type=task_type)
            )

            if task_type == "review":
                effective_context = agent_request.effective_context()
                self._validate_review_payload(agent_request, effective_context)

            agent = self.registry.get(task_type)
            if agent is None:
                self._raise_agent_not_found(task_type)

            self.hooks.emit(
                AgentSelected(task_type=task_type, agent_type=agent.agent_type)
            )

            response = await agent.execute(agent_request)
            response.task_type = task_type
            response.session_id = session_id or response.session_id

            if session_svc is not None and session is not None:
                session_svc.append_assistant_turn(
                    session,
                    content=response.output,
                    agent=response.agent,
                    task_type=task_type,
                    matter_id=session.matter.matter_id,
                )
                session_svc.capture_matter_from_response(session, response)
                session_svc.capture_matter_from_request(session, agent_request)
                memory_artifacts = await session_svc.maybe_persist_long_term_memory(
                    session, response, task_type
                )
                if memory_artifacts:
                    response.artifacts = {**response.artifacts, **memory_artifacts}
                session_svc.schedule_fact_extraction(
                    session, task_type=task_type, response=response
                )
                session_svc.update_summary(session)
                # Blocking DB/file I/O — offload (see load_or_create above).
                await asyncio.to_thread(session_svc.persist, session)

        latency_ms = (time.perf_counter() - started) * 1000
        logger.info(
            "orchestrator completed task_type=%s success=%s awaiting_input=%s latency_ms=%.0f",
            task_type,
            response.success,
            response.awaiting_input,
            latency_ms,
        )
        self.hooks.emit(
            Latency(operation="orchestrator.handle", latency_ms=latency_ms)
        )
        return response

    @staticmethod
    def _validate_review_payload(request: AgentRequest, context: dict) -> None:
        session_block = context.get("session") or {}
        matter = session_block.get("matter") or {}

        contract_text = (
            request.contract_text
            or context.get("contract_text")
            or matter.get("contract_text")
            or ""
        )
        if isinstance(contract_text, str):
            contract_text = contract_text.strip()
        else:
            contract_text = str(contract_text or "").strip()

        contract_document_id = (
            request.contract_document_id
            or context.get("contract_document_id")
            or matter.get("contract_document_id")
            or ""
        )
        if isinstance(contract_document_id, str):
            contract_document_id = contract_document_id.strip()
        else:
            contract_document_id = str(contract_document_id or "").strip()

        if not contract_document_id and not contract_text:
            raise ReviewPayloadError("Review requires contract_text or contract_document_id")

        policy_source = request.policy_source or context.get("policy_source") or "indexed"
        policy_document_ids = (
            request.policy_document_ids
            or context.get("policy_document_ids")
            or matter.get("policy_document_ids")
            or []
        )
        if policy_source == "session" and not policy_document_ids:
            raise ReviewPayloadError(
                "Review requires policy_document_ids when policy_source=session"
            )

    def _raise_agent_not_found(self, task_type: str) -> NoReturn:
        self.hooks.emit(
            Failure(
                operation="orchestrator.handle",
                error=f"No agent registered for task_type={task_type}",
                recoverable=False,
            )
        )
        raise AgentNotFoundError(
            f"No agent registered for task_type='{task_type}'. "
            f"Available: {self.registry.list_task_types()}"
        )
