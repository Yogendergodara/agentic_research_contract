"""Re-export memory namespace types from the research agent package."""

from research_agent.memory_namespace import (
    MemoryNamespace,
    MemoryPaths,
    UserRole as MemoryUserRole,
    apply_config_namespace,
    get_active_namespace,
    resolve_memory_paths,
    set_memory_namespace,
)

__all__ = [
    "MemoryNamespace",
    "MemoryPaths",
    "MemoryUserRole",
    "apply_config_namespace",
    "get_active_namespace",
    "resolve_memory_paths",
    "set_memory_namespace",
]
