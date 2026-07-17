"""Per-request outbound auth token propagation for internal MCP clients.

legal_ai_platform is both a server (validating inbound Bearer tokens from the
Java gateway) and a client (calling retrieval-mcp/document-mcp/reasoning-mcp,
which also require AUTH_REQUIRED=true). Those servers trust the same shared
JWT_SECRET, so the simplest correct fix is to reuse the already-validated
inbound token as the outbound one — mirrors the pattern research_agent's own
RetrievalMCPClient already uses (see
research_agent.retrieval_bridge.set_request_context /
get_auth_token), which BaseMCPClient-derived clients (retrieval_client,
document_client, reasoning_client on PlatformContainer) did not have.

A contextvars.ContextVar isolates concurrent requests correctly (each gets
its own asyncio Task) as long as it's set early in the request handler,
before any downstream MCP client call happens in that same call chain.
"""

from __future__ import annotations

import contextvars

_outbound_token: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "outbound_mcp_auth_token", default=None
)


def set_outbound_auth_token(token: str | None) -> None:
    _outbound_token.set(token)


def get_outbound_auth_token() -> str | None:
    return _outbound_token.get()
