"""Generic agent request/response envelopes."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator

from legal_ai_platform.models.research import ResearchMode


class PolicyInput(BaseModel):
    """Company policy text for contract compliance review."""

    title: str = "Policy"
    text: str = Field(..., min_length=1)
    policy_type: str | None = None


class AgentRequest(BaseModel):
    """Generic task envelope sent to any agent via the orchestrator.

    All clients use ``POST /query`` on the platform gateway. For contract review,
    set ``task_type`` to ``review`` and supply ``contract_text`` (raw PDF extract)
    or ``contract_document_id``. Policies are discovered from the tenant index
    unless ``policy_source=session`` and ``policy_document_ids`` are provided.
    """

    # Accept legacy ``thread_id`` as an input alias for ``session_id`` (review-agent
    # code uses thread_id; the platform standardized on session_id — same value).
    model_config = ConfigDict(populate_by_name=True)

    query: str = ""
    task_type: str | None = Field(
        default=None,
        description="Explicit task type: research, review, drafting, …",
    )
    mode: ResearchMode = Field(
        default=ResearchMode.NORMAL,
        description="Research depth mode: 'normal' (fast, default) or 'deep' (exhaustive memo)",
    )
    context: dict[str, Any] = Field(default_factory=dict)
    tenant_id: str | None = Field(
        default=None,
        description="Super-admin only: operate inside a tenant context. Ignored for other roles.",
    )
    user_id: str | None = Field(
        default=None,
        description="Set by gateway from JWT; not trusted from client.",
    )
    role: str | None = Field(
        default=None,
        description="Set by gateway from JWT; not trusted from client.",
    )
    max_results: int = Field(default=10, ge=1, le=100)
    session_id: str | None = Field(
        default=None,
        validation_alias=AliasChoices("session_id", "thread_id"),
        description=(
            "Frontend-owned conversation session id. "
            "Reuse the same value on every turn; null for anonymous guests."
        ),
    )
    project_id: str | None = Field(
        default=None,
        description="Optional project/matter scope for project-specific memory loading.",
    )
    matter_id: str | None = Field(
        default=None,
        description=(
            "Optional legal matter identifier. When set, episodic recall and semantic "
            "facts are scoped to this matter across sessions."
        ),
    )
    conversation_history: list[dict[str, str]] | None = Field(
        default=None,
        description=(
            "Prior conversation turns as [{role, content}] dicts. "
            "Used for context-aware intent classification and response formatting."
        ),
    )
    response_strategy: str | None = Field(
        default=None,
        description="Response format strategy chosen by ResponseStrategySelector.",
    )
    response_max_length: str | None = Field(
        default=None,
        description="Target response length: 'short', 'medium', or 'long'.",
    )
    response_required_sections: list[str] | None = Field(
        default=None,
        description="Ordered list of section names the response must include, from ResponseStrategySelector.",
    )

    # Review agent fields (optional top-level; may also live in context)
    contract_text: str | None = Field(
        default=None,
        description="Plain contract text for compliance review",
    )
    contract_document_id: str | None = Field(
        default=None,
        description="Pre-synced contract UUID in document-mcp (prod path)",
    )
    contract_title: str | None = None
    policies: list[PolicyInput] | None = None
    contract_type: str | None = None
    policy_type: str | None = None
    policy_document_ids: list[str] | None = Field(
        default=None,
        description=(
            "Policy document UUIDs for review. Required when policy_source='session'. "
            "When policy_source='indexed' (default), omit this field for tenant-wide discovery."
        ),
    )
    policy_source: Literal["indexed", "session"] = Field(
        default="indexed",
        description="indexed=tenant-wide discovery; session=request-scoped policy_document_ids",
    )
    persist: bool | None = Field(
        default=None,
        description="When false (default), delete inline contract index after successful review",
    )

    @field_validator("policies", mode="before")
    @classmethod
    def coerce_policies(cls, value: Any) -> Any:
        if value is None:
            return None
        if not isinstance(value, list):
            raise TypeError("policies must be a list")
        return value

    def effective_context(self) -> dict[str, Any]:
        """Merge top-level review fields into context for agents."""
        merged = dict(self.context)
        if self.contract_text is not None:
            merged["contract_text"] = self.contract_text
        if self.contract_document_id is not None:
            merged["contract_document_id"] = self.contract_document_id
        if self.contract_title is not None:
            merged["contract_title"] = self.contract_title
        if self.policies is not None:
            merged["policies"] = [
                p.model_dump() if isinstance(p, PolicyInput) else p for p in self.policies
            ]
        if self.contract_type is not None:
            merged["contract_type"] = self.contract_type
        if self.policy_type is not None:
            merged["policy_type"] = self.policy_type
        if self.policy_document_ids is not None:
            merged["policy_document_ids"] = self.policy_document_ids
        if self.policy_source != "indexed":
            merged["policy_source"] = self.policy_source
        if self.persist is not None:
            merged["persist"] = self.persist
        return merged

    @property
    def thread_id(self) -> str | None:
        """Compatibility alias: review-agent code reads ``thread_id``."""
        return self.session_id


class AgentResponse(BaseModel):
    """Generic response envelope returned by any agent."""

    model_config = ConfigDict(populate_by_name=True)

    agent: str
    task_type: str
    output: str = ""
    artifacts: dict[str, Any] = Field(default_factory=dict)
    events: list[dict[str, Any]] = Field(default_factory=list)
    error: str | None = None
    success: bool = True
    session_id: str | None = Field(
        default=None,
        validation_alias=AliasChoices("session_id", "thread_id"),
        description="Echo of the request session_id (same value, never a newly generated id)",
    )
    awaiting_input: bool = Field(
        default=False,
        description="True when the agent needs a follow-up reply (e.g. a clarification)",
    )
    research_directions: list[str] = Field(
        default_factory=list,
        description="Pre-research direction options for the user to choose from; non-empty when awaiting_input=True and the agent is presenting research angles",
    )
    response_usable: bool | None = Field(
        default=None,
        description="Canonical review-lane usability; mirrored from artifacts by ReviewRouter envelope",
    )
    incomplete: bool | None = Field(
        default=None,
        description="Review incomplete (fail-open, timeout); review lane only",
    )
    degraded: bool | None = Field(
        default=None,
        description="Soft-fail F5/F6 content loss; review lane only",
    )
    error_code: str | None = Field(
        default=None,
        description="Machine-readable review failure code when success=false",
    )

    @property
    def thread_id(self) -> str | None:
        """Compatibility alias: review-agent code reads ``thread_id``."""
        return self.session_id
