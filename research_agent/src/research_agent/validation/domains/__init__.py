"""Domain-specific validation adapters."""

from research_agent.validation.domains.generic import GenericDomainAdapter
from research_agent.validation.domains.legal import LegalDomainAdapter

__all__ = ["GenericDomainAdapter", "LegalDomainAdapter"]


def get_domain_adapter(domain: str):
    """Return the validation adapter for the configured domain."""
    if domain == "legal":
        return LegalDomainAdapter()
    return GenericDomainAdapter()
