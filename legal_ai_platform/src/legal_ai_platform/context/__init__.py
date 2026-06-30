"""Context management: history scoring, reference detection, query rewriting."""

from legal_ai_platform.context.context_manager import ContextManager, ContextSummary
from legal_ai_platform.context.query_rewriter import QueryRewriter

__all__ = ["ContextManager", "ContextSummary", "QueryRewriter"]
